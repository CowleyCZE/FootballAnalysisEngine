"""MasterOrchestrator — koordinace pipeline (TODO split orchestrator.py).

Těžské bloky byly rozděleny do modulů:
  - app/orchestrator/match_factory.py       (get_or_create_match, MatchIdentity loader)
  - app/orchestrator/task_dispatcher.py     (dispatch research tasků/jobů)
  - app/orchestrator/pipeline_lifecycle.py  (tick, summary, sufficiency, opravy)
Zde zůstává jen koordinace: start pipeline, týmový research a fasáda MatchOrchestrator.
Veřejné API (get_or_create_match, MasterOrchestrator, MatchOrchestrator) se nemění.
"""
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.database.connection import init_database_schema
from app.jobs.queue import JobQueue
from app.orchestrator.config import PipelineConfig
from app.orchestrator.coverage import CoverageEngine
from app.orchestrator.match_factory import MatchFactoryMixin, get_or_create_match  # noqa: F401 (re-export)
from app.orchestrator.match_resolver import parse_to_utc
from app.orchestrator.models import AnalysisRequest
from app.orchestrator.pipeline_lifecycle import PipelineLifecycleMixin
from app.orchestrator.recovery import PipelineRecovery
from app.orchestrator.research_planner import ResearchPlanner
from app.orchestrator.scheduler import DependencyScheduler
from app.orchestrator.state_machine import MatchState, MatchStateMachine
from app.orchestrator.task_dispatcher import TaskDispatcherMixin


class MasterOrchestrator(MatchFactoryMixin, TaskDispatcherMixin, PipelineLifecycleMixin):
    """
    Hlavní orchestrátor pipeline — řídí celý životní cyklus analýzy zápasu.
    Start pipeline jde přes: Match Identity → Research Planner → Research Tasks (joby).
    """

    def __init__(self, db_path: str = "database/football.db", config_path: str = "config/pipeline.yaml"):
        self.db_path = db_path
        self.config = PipelineConfig.load(config_path)
        self.queue = JobQueue(db_path=db_path)
        self.state_machine = MatchStateMachine(db_path=db_path)
        self.recovery = PipelineRecovery(db_path=db_path, timeout_seconds=self.config["orchestrator"]["worker_timeout"])
        self.scheduler = DependencyScheduler(db_path=db_path)
        self.planner = ResearchPlanner()
        self.coverage_engine = CoverageEngine(db_path=db_path)
        init_database_schema(db_path)

    def start_pipeline(self, match_id: int, data_cutoff_at: Optional[datetime] = None) -> str:
        """Spustí pipeline pro existující zápas: Match Identity → Research Planner → Jobs."""
        # Živý běh 19. kola (10. 12. 2026, match_id 983–990): volání bez explicitního
        # cutoffu uložilo do pipeline_runs NULL a všech 112 RESEARCH jobů pak
        # selhalo v research_workeru na "data_cutoff_at is missing or invalid".
        # API i menu cutoff na teď defaultují ("vše známé do teď") — sjednoceno i zde.
        if data_cutoff_at is None:
            data_cutoff_at = datetime.now(timezone.utc)
        match_identity = self._get_match_identity_from_id(match_id, data_cutoff_at=data_cutoff_at)
        if not match_identity:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            row = cursor.execute("SELECT status FROM matches WHERE id = ?", (match_id,)).fetchone()
            conn.close()
            if row:
                st = row[0] if row[0] else "NULL/EMPTY"
                raise ValueError(f"Match {match_id} exists but status is '{st}' (only explicit status RESOLVED is allowed). Pipeline cannot start.")
            raise ValueError(f"Match {match_id} does not exist")

        run_id = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_M{match_id}_{uuid.uuid4().hex[:4]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        max_cycles = self.config["orchestrator"]["audit_max_cycles"]
        cutoff_iso = match_identity.data_cutoff_at.isoformat() if match_identity.data_cutoff_at else None

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO runs(run_id,status,started_at,pipeline_version,config_hash) VALUES(?,?,?,?,?)",
                (run_id, "RUNNING", now_iso, "part-11", None),
            )
            run_db_id = conn.execute(
                "SELECT id FROM runs WHERE run_id=?", (run_id,)
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO pipeline_runs(run_id,match_id,state,cycle,max_cycles,data_cutoff_at,started_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (run_id, match_id, MatchState.NEW, 1, max_cycles, cutoff_iso, now_iso, now_iso),
            )

        self.state_machine.transition_to(run_id, MatchState.DISCOVERY, "Match Identity resolved")

        tasks = self.planner.create_plan(match_identity)
        self._dispatch_research_tasks(tasks, match_id, run_id, match_identity)
        return run_id

    def start_pipeline_from_request(self, request: AnalysisRequest) -> str:
        """Vyhledá nebo založí zápas v DB a spustí pro něj kanonickou pipeline."""
        scheduled_utc = parse_to_utc(request.scheduled_at, getattr(request, "timezone", "Europe/Prague"))
        match_id = get_or_create_match(
            db_path=self.db_path,
            home_team=request.home_team,
            away_team=request.away_team,
            competition=request.competition,
            scheduled_at=scheduled_utc,
            venue=getattr(request, "venue", None),
        )
        cutoff_dt = parse_to_utc(request.data_cutoff_at, getattr(request, "timezone", "Europe/Prague")) if request.data_cutoff_at else None
        return self.start_pipeline(match_id, data_cutoff_at=cutoff_dt)

    def start_team_profile_research(self, team_id: int) -> tuple[str, str]:
        """Queue reusable standalone research for one registered team, without inventing a match."""
        now = datetime.now(timezone.utc)
        run_id = f"{now.strftime('%Y%m%d_%H%M%S')}_T{int(team_id)}_{uuid.uuid4().hex[:4]}"
        task_uuid = f"TEAM-PROFILE-{team_id}-{uuid.uuid4().hex[:8]}"
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            team = conn.execute("SELECT id, name FROM teams WHERE id=?", (int(team_id),)).fetchone()
            if not team:
                raise ValueError(f"Tým #{team_id} v databázi neexistuje.")
            team_name = str(team["name"])
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO runs(run_id,status,started_at,pipeline_version) VALUES(?,?,?,?)",
                         (run_id, "RUNNING", now.isoformat(), "team-profile-v1"))
            run_db_id = int(conn.execute("SELECT id FROM runs WHERE run_id=?", (run_id,)).fetchone()[0])
            cur = conn.execute("""
                INSERT INTO research_tasks(run_id,run_db_id,match_id,task_uuid,domain,task_type,description,
                    required,priority,capabilities_json,data_cutoff_at,home_team,away_team,competition,
                    scheduled_at,venue,status)
                VALUES(?,?,NULL,?,'TEAM_PROFILE','NEWS_COLLECTION',?,1,100,'[\"SEARCH\",\"CRAWL\"]',?,?, '', '', ?,NULL,'PLANNED')
            """, (run_id, run_db_id, task_uuid, f"Vyhledej a ulož ověřený profil týmu {team_name}.",
                  now.isoformat(), team_name, now.isoformat()))
            task_id = int(cur.lastrowid)
            payload = {"team_only": True, "team_name": team_name, "subject_team_id": int(team_id),
                       "task_id": task_id, "task_uuid": task_uuid, "task_type": "NEWS_COLLECTION",
                       "domain": "TEAM_PROFILE", "description": f"Vyhledej a ulož ověřený profil týmu {team_name}.",
                       "required": True, "priority": 100, "run_id": run_id, "run_db_id": run_db_id,
                       "data_cutoff_at": now.isoformat(), "db_path": self.db_path}
            job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"football-analysis:{run_id}:{task_uuid}"))
            fingerprint = self.queue.generate_fingerprint("RESEARCH", None, payload, run_id)
            self.queue.store.create_job_on_connection(conn, job_id, "RESEARCH", None, run_id, payload,
                                                      fingerprint, 100, 3)
            conn.execute("UPDATE research_tasks SET job_id=?,status='QUEUED',updated_at=CURRENT_TIMESTAMP WHERE id=?",
                         (job_id, task_id))
            conn.commit()
        return run_id, job_id


class MatchOrchestrator:
    """
    Fasáda delegující na MasterOrchestrator.
    Přijme AnalysisRequest, založí zápas jako RESOLVED v DB,
    a spustí kanonickou pipeline přes MasterOrchestrator.
    """

    def __init__(self, db_path: str = "database/football.db", config_path: str = "config/pipeline.yaml"):
        self.db_path = db_path
        self.master = MasterOrchestrator(db_path=db_path, config_path=config_path)

    def start_analysis_run(self, request: AnalysisRequest) -> Dict[str, Any]:
        """
        Spustí nový analytický běh delegací na MasterOrchestrator.
        """
        run_id = self.master.start_pipeline_from_request(request)

        with sqlite3.connect(self.db_path) as conn:
            match_id = conn.execute("SELECT match_id FROM pipeline_runs WHERE run_id=?", (run_id,)).fetchone()[0]
            tasks_count = conn.execute("SELECT COUNT(*) FROM research_tasks WHERE run_id=?", (run_id,)).fetchone()[0]
            jobs_count = conn.execute("SELECT COUNT(*) FROM jobs WHERE run_id=?", (run_id,)).fetchone()[0]

        return {
            "run_id": run_id,
            "match_id": match_id,
            "status": "DISCOVERY",
            "tasks_count": tasks_count,
            "jobs_created": jobs_count,
        }
