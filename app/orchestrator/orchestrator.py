import json
import sqlite3
import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, List

from app.orchestrator.config import PipelineConfig
from app.orchestrator.state_machine import MatchStateMachine, MatchState
from app.orchestrator.recovery import PipelineRecovery
from app.orchestrator.scheduler import DependencyScheduler
from app.orchestrator.match_resolver import parse_to_utc
from app.database.team_identity import canonical_team_key
from app.orchestrator.research_planner import ResearchPlanner
from app.orchestrator.coverage import CoverageEngine
from app.orchestrator.models import AnalysisRequest, MatchIdentity, TaskRequirement
from app.search.source_registry import SearchSourceRegistry as _PublisherRegistry
from app.database.team_identity import get_or_create_team

logger = logging.getLogger(__name__)

_TASK_TYPE_TO_JOB_TYPE = {
    "FACT_COLLECTION": "RESEARCH",
    "STAT_COLLECTION": "STATISTICS",
    "NEWS_COLLECTION": "RESEARCH",
}


# Bloky výsledku STATISTICS, jejichž vlastní `sample_size`/pokrytí je volitelné.
_OPTIONAL_SAMPLE_BLOCKS = frozenset({
    "head_to_head", "xg_aggregate", "imported_xg_rates", "features", "research_context",
})


def get_or_create_match(
    db_path: str,
    home_team: str,
    away_team: str,
    competition: str,
    scheduled_at: datetime,
    venue: Optional[str] = None,
    kickoff_time_known: bool = False,
    kickoff_time_source: Optional[str] = None,
) -> int:
    """Technická validace a přímé vytvoření/načtení zápasu se stavem RESOLVED."""
    if not home_team or not str(home_team).strip():
        raise ValueError("Domácí tým (home_team) nesmí být prázdný.")
    if not away_team or not str(away_team).strip():
        raise ValueError("Hostující tým (away_team) nesmí být prázdný.")
    if not competition or not str(competition).strip():
        raise ValueError("Soutěž (competition) nesmí být prázdná.")
    if not isinstance(scheduled_at, datetime):
        raise ValueError("Čas zápasu (scheduled_at) musí být platný datetime.")

    home_clean = str(home_team).strip()
    away_clean = str(away_team).strip()
    comp_clean = str(competition).strip()

    # TODO bod 51: sjednocená normalizace jmen přes canonical_team_key (stejná jako
    # v team_identity / research) — "Sigma Olomouc" a "SK Sigma Olomouc" jsou tatáž identita.
    home_norm = canonical_team_key(home_clean)
    away_norm = canonical_team_key(away_clean)
    comp_norm = " ".join(comp_clean.lower().split())

    # Edge case: stejný tým proti sobě (přes kanonický klíč — i přes klubové předpony
    # jako "SK"/"FK"). Ochrana před smysluplně neplatným zápasem.
    if home_norm and away_norm and home_norm == away_norm:
        raise ValueError(
            f"Domácí a hostující tým jsou stejný tým ('{home_clean}') — zápas nelze vytvořit."
        )

    with sqlite3.connect(db_path, timeout=30) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        cursor = conn.cursor()

        home_id = get_or_create_team(conn, home_clean, comp_clean)
        away_id = get_or_create_team(conn, away_clean, comp_clean)

        # Get or create competition
        row = cursor.execute(
            "SELECT id FROM competitions WHERE lower(name) = ?", (comp_norm,)
        ).fetchone()
        if row:
            comp_id = int(row["id"])
        else:
            cursor.execute(
                "INSERT OR IGNORE INTO competitions (name) VALUES (?)",
                (comp_clean,),
            )
            row = cursor.execute(
                "SELECT id FROM competitions WHERE lower(name) = ?", (comp_norm,)
            ).fetchone()
            comp_id = int(row["id"]) if row else int(cursor.lastrowid)

        scheduled_iso = scheduled_at.isoformat()

        # Check existing match
        match_row = cursor.execute(
            """
            SELECT id FROM matches
            WHERE home_team_id = ? AND away_team_id = ? AND scheduled_at = ?
        """,
            (home_id, away_id, scheduled_iso),
        ).fetchone()

        if match_row:
            match_id = int(match_row["id"])
            cursor.execute(
                "UPDATE matches SET status = 'RESOLVED', competition = ?, competition_id = ?, venue=COALESCE(?,venue), kickoff_time_known=MAX(kickoff_time_known,?), kickoff_time_source=CASE WHEN ? THEN COALESCE(?,kickoff_time_source) ELSE kickoff_time_source END WHERE id = ?",
                (comp_clean, comp_id, venue, int(kickoff_time_known), int(kickoff_time_known), kickoff_time_source, match_id),
            )
        else:
            cursor.execute(
                """
                INSERT INTO matches (home_team_id, away_team_id, competition_id, competition, scheduled_at, status, venue, kickoff_time_known, kickoff_time_source)
                VALUES (?, ?, ?, ?, ?, 'RESOLVED', ?, ?, ?)
            """,
                (home_id, away_id, comp_id, comp_clean, scheduled_iso, venue, int(kickoff_time_known), kickoff_time_source if kickoff_time_known else None),
            )
            match_id = int(cursor.lastrowid)

        conn.commit()
        return match_id


from app.jobs.queue import JobQueue
from app.jobs.models import JobStatus, JobPriority
from app.database.connection import init_database_schema


class MasterOrchestrator:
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

    def _get_match_identity_from_id(self, match_id: int, data_cutoff_at: Optional[datetime] = None) -> Optional[MatchIdentity]:
        """Načte MatchIdentity z databáze na základě match_id."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        try:
            cursor.execute("""
                SELECT m.id as match_id, m.home_team_id, m.away_team_id,
                       m.competition_id, m.scheduled_at, m.venue, m.status,
                       th.name as home_team, ta.name as away_team, COALESCE(c.name, m.competition, '') as competition
                FROM matches m
                LEFT JOIN teams th ON m.home_team_id = th.id
                LEFT JOIN teams ta ON m.away_team_id = ta.id
                LEFT JOIN competitions c ON m.competition_id = c.id
                WHERE m.id = ?
            """, (match_id,))
            row = cursor.fetchone()
            if not row:
                return None

            match_status = row["status"] if ("status" in row.keys() and row["status"]) else None
            if match_status != "RESOLVED":
                cursor.execute("UPDATE matches SET status='RESOLVED' WHERE id=?", (match_id,))
                conn.commit()
                match_status = "RESOLVED"

            scheduled_str = row["scheduled_at"]
            if not scheduled_str:
                return None
            try:
                scheduled_dt = parse_to_utc(scheduled_str)
            except Exception:
                return None

            cutoff_dt = None
            if data_cutoff_at is not None:
                cutoff_dt = parse_to_utc(data_cutoff_at)

            return MatchIdentity(
                match_id=row["match_id"],
                home_team_id=row["home_team_id"],
                away_team_id=row["away_team_id"],
                competition_id=row["competition_id"],
                home_team=row["home_team"] or f"Team_{row['home_team_id']}",
                away_team=row["away_team"] or f"Team_{row['away_team_id']}",
                competition=row["competition"] or "Unknown Competition",
                scheduled_at=scheduled_dt,
                data_cutoff_at=cutoff_dt,
                venue=row["venue"] if "venue" in row.keys() else None,
                status=match_status,
            )
        finally:
            conn.close()

    def _dispatch_research_tasks(self, tasks: List[TaskRequirement], match_id: int, run_id: str, match_identity: MatchIdentity) -> List[str]:
        """Persist ResearchTasks and jobs in one SQLite transaction with explicit job dependencies."""
        created = []
        task_uuid_to_job_id = {}
        task_uuid_to_job_pk = {}

        with sqlite3.connect(self.db_path, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT id FROM runs WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                raise KeyError(run_id)
            run_db_id = int(row["id"])

            for task in tasks:
                row = conn.execute("SELECT id, job_id FROM research_tasks WHERE run_id=? AND task_uuid=?", (run_id, task.task_uuid)).fetchone()
                if row and row["job_id"]:
                    created.append(row["job_id"])
                    job_pk = conn.execute("SELECT id FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone()[0]
                    task_uuid_to_job_id[task.task_uuid] = row["job_id"]
                    task_uuid_to_job_pk[task.task_uuid] = int(job_pk)
                    continue

                cutoff_iso = match_identity.data_cutoff_at.isoformat() if match_identity.data_cutoff_at else None

                if row:
                    task_id = int(row["id"])
                else:
                    cur = conn.execute("INSERT INTO research_tasks(run_id,run_db_id,match_id,task_uuid,domain,task_type,description,required,priority,capabilities_json,data_cutoff_at,home_team,away_team,competition,scheduled_at,venue,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (run_id,run_db_id,match_id,task.task_uuid,task.domain,task.task_type,task.description,1 if task.required else 0,task.priority,json.dumps(task.capabilities_required),cutoff_iso,match_identity.home_team,match_identity.away_team,match_identity.competition,match_identity.scheduled_at.isoformat(),match_identity.venue,"PLANNED"))
                    task_id = int(cur.lastrowid)

                job_type = _TASK_TYPE_TO_JOB_TYPE.get(task.task_type, "RESEARCH")
                payload = {
                    "task_id": task_id,
                    "task_uuid": task.task_uuid,
                    "task_type": task.task_type,
                    "required": bool(task.required),
                    "domain": task.domain,
                    "description": task.description,
                    "run_id": run_id,
                    "run_db_id": run_db_id,
                    "match_id": match_id,
                    "home_team_id": match_identity.home_team_id,
                    "away_team_id": match_identity.away_team_id,
                    "subject_team_id": task.subject_team_id,
                    "home_team": match_identity.home_team,
                    "away_team": match_identity.away_team,
                    "competition": match_identity.competition,
                    "scheduled_at": match_identity.scheduled_at.isoformat(),
                    "venue": match_identity.venue,
                    "data_cutoff_at": cutoff_iso,
                    "cutoff_datetime": cutoff_iso,
                    "cutoff": cutoff_iso,
                    "capabilities_required": task.capabilities_required,
                    "worker_capability": job_type,
                    "db_path": self.db_path,
                    "attempt_number": int(task.attempt_number or 1),
                    "repair_strategy": task.repair_strategy,
                    "avoid_sources": list(task.avoid_sources or []),
                }
                job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "football-analysis:%s:%s" % (run_id, task.task_uuid)))
                fingerprint = self.queue.generate_fingerprint(job_type, match_id, payload, run_id)
                self.queue.store.create_job_on_connection(conn, job_id, job_type, match_id, run_id, payload, fingerprint, int(task.priority), 3)

                job_pk = conn.execute("SELECT id FROM jobs WHERE job_id=?", (job_id,)).fetchone()[0]
                task_uuid_to_job_id[task.task_uuid] = job_id
                task_uuid_to_job_pk[task.task_uuid] = int(job_pk)

                conn.execute("UPDATE research_tasks SET job_id=?,status='QUEUED',updated_at=CURRENT_TIMESTAMP WHERE id=?", (job_id, task_id))
                created.append(job_id)

            for task in tasks:
                if task.depends_on:
                    job_id = task_uuid_to_job_id[task.task_uuid]
                    job_pk = task_uuid_to_job_pk[task.task_uuid]
                    has_deps = False
                    for dep_uuid in task.depends_on:
                        parent_job_pk = task_uuid_to_job_pk.get(dep_uuid)
                        if parent_job_pk and parent_job_pk != job_pk:
                            conn.execute("INSERT OR IGNORE INTO job_dependencies(job_id, depends_on_job_id) VALUES(?, ?)", (job_pk, parent_job_pk))
                            has_deps = True

                    if has_deps:
                        conn.execute("UPDATE jobs SET status='BLOCKED' WHERE id=? AND status='PENDING'", (job_pk,))
                        conn.execute("UPDATE research_tasks SET status='BLOCKED' WHERE job_id=? AND status='QUEUED'", (job_id,))

            conn.commit()
        return created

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

    def advance_run(self, run_id: str, max_ticks: int = 10) -> str:
        """Opakovaně volá tick(run_id), dokud se stav neposune nebo není dosažen limit max_ticks."""
        if not run_id:
            return ""
        for _ in range(max_ticks):
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT state FROM pipeline_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                break
            state_before = row[0]
            self.tick(run_id)
            with sqlite3.connect(self.db_path) as conn:
                row_after = conn.execute("SELECT state FROM pipeline_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row_after:
                break
            state_after = row_after[0]
            if state_before == state_after:
                break
        with sqlite3.connect(self.db_path) as conn:
            row_final = conn.execute("SELECT state FROM pipeline_runs WHERE run_id = ?", (run_id,)).fetchone()
        return row_final[0] if row_final else ""

    def build_run_summary(self, run_id: str) -> Dict[str, Any]:
        """Agreguje souhrn běhu s jmenovateli: počty zápasů/běhů/jobů, rozpad jobů
        podle typu a stavu, coverage povinných domén research a důvod UNRESOLVED."""
        if not run_id:
            return {}
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            run = conn.execute(
                "SELECT match_id, state, cycle, max_cycles, error_text FROM pipeline_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if not run:
                return {}
            match_id = run["match_id"]
            runs_for_match = conn.execute(
                "SELECT COUNT(*) FROM pipeline_runs WHERE match_id = ?", (match_id,)
            ).fetchone()[0]
            jobs = conn.execute(
                "SELECT id, job_id, job_type, status, attempts, payload_json, result_json, error_text "
                "FROM jobs WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
            tasks = conn.execute(
                "SELECT domain, status, required FROM research_tasks WHERE run_id = ?",
                (run_id,),
            ).fetchall()

        jobs_by_type: Dict[str, Dict[str, Any]] = {}
        required_not_successful = []
        has_statistics_success = any(
            j["job_type"] == "STATISTICS" and j["status"] == JobStatus.SUCCESS for j in jobs
        )
        research_reason_codes = []
        for job in jobs:
            job_type = str(job["job_type"])
            status = str(job["status"].value if isinstance(job["status"], JobStatus) else job["status"])
            bucket = jobs_by_type.setdefault(job_type, {"total": 0, "statuses": {}})
            bucket["total"] += 1
            bucket["statuses"][status] = bucket["statuses"].get(status, 0) + 1

            payload = {}
            if job["payload_json"]:
                try:
                    payload = json.loads(job["payload_json"])
                except Exception:
                    payload = {}
            if payload.get("required", True) and status != "SUCCESS":
                tolerated = has_statistics_success and job_type == "RESEARCH"
                required_not_successful.append({
                    "job_type": job_type,
                    "status": status,
                    "attempts": job["attempts"],
                    "accepted": bool(tolerated),
                    "error_text": (job["error_text"] or "")[:200] or None,
                })

            if job_type == "RESEARCH" and job["result_json"]:
                try:
                    result = json.loads(job["result_json"])
                except Exception:
                    result = None
                if isinstance(result, dict) and result.get("reason_code"):
                    research_reason_codes.append({
                        "reason_code": str(result.get("reason_code")),
                        "retriable": bool(result.get("retriable")),
                        "result_status": str(result.get("status") or ""),
                    })

        tasks_by_domain: Dict[str, Dict[str, Any]] = {}
        for task in tasks:
            domain = str(task["domain"])
            status = str(task["status"])
            bucket = tasks_by_domain.setdefault(domain, {"total": 0, "required": 0, "statuses": {}})
            bucket["total"] += 1
            if task["required"]:
                bucket["required"] += 1
            bucket["statuses"][status] = bucket["statuses"].get(status, 0) + 1

        required_tasks = [t for t in tasks if t["required"]]
        required_tasks_successful = [t for t in required_tasks if str(t["status"]).upper() == "SUCCESS"]
        state = str(run["state"])
        error_text = run["error_text"]

        return {
            "run_id": run_id,
            "match_id": match_id,
            "state": state,
            "cycle": run["cycle"],
            "max_cycles": run["max_cycles"],
            "counts": {
                "matches": 1,
                "runs_for_match": int(runs_for_match),
                "jobs": len(jobs),
                "research_tasks": len(tasks),
            },
            "jobs_by_type": jobs_by_type,
            "required_jobs": {
                "not_successful_count": len(required_not_successful),
                "items": required_not_successful,
            },
            "research_reason_codes": research_reason_codes,
            "domains": {
                "total": len(tasks_by_domain),
                "required_tasks": len(required_tasks),
                "required_tasks_successful": len(required_tasks_successful),
                "by_domain": tasks_by_domain,
            },
            "unresolved": {
                "is_unresolved": state == MatchState.UNRESOLVED,
                "reason": error_text if state == MatchState.UNRESOLVED else None,
            },
        }

    def _is_statistics_data_sufficient(self, jobs: List[Any], run_id: Optional[str] = None) -> bool:
        stat_jobs = [j for j in jobs if j["job_type"] == "STATISTICS" and j["status"] == JobStatus.SUCCESS]
        if not stat_jobs:
            return False

        def _is_dict_ok(data: Any) -> bool:
            if not isinstance(data, dict):
                return True
            st = str(data.get("status") or "").upper()
            # Jedno pravidlo (TODO 2.7): bez historie obou týmů i s historií jen jednoho týmu
            # (prior_only) engine vrací INSUFFICIENT_DATA a pipeline končí UNRESOLVED.
            # Starý stav COMPLETED_WITH_PRIOR se nikdy nepřijímá (fail-closed).
            if st in ("INSUFFICIENT_DATA", "INVALID_DATA", "NO_DATA", "COMPLETED_WITH_PRIOR"):
                return False
            factors = (data.get("prediction") or {}).get("factors") if isinstance(data.get("prediction"), dict) else None
            if isinstance(factors, dict) and factors.get("prior_only"):
                return False
            ss = data.get("sample_size")
            if ss is not None:
                try:
                    if int(ss) == 0:
                        return False
                except (ValueError, TypeError):
                    pass
            # `coverage` currently describes optional xG coverage, not whether
            # the result/goal history itself exists. Zero xG coverage alone
            # must not suppress a valid goals-only forecast.
            # Vnořené bloky s volitelným vzorkem (H2H, xG agregace, importované xG,
            # rysy, výzkumný kontext) mohou mít legitimně `sample_size == 0`
            # (např. nově postoupivší klub bez vzájemných zápasů) – o dostatku dat
            # rozhoduje celkový `sample_size`, `status` a `prior_only`, ne ony.
            for k, v in data.items():
                if k in _OPTIONAL_SAMPLE_BLOCKS:
                    continue
                if isinstance(v, dict):
                    if not _is_dict_ok(v):
                        return False
                elif isinstance(v, list):
                    for item in v:
                        if isinstance(item, dict) and not _is_dict_ok(item):
                            return False
            return True

        for sj in stat_jobs:
            raw = sj["result_json"] if "result_json" in sj.keys() else None
            if raw:
                try:
                    res = json.loads(raw) if isinstance(raw, str) else raw
                    if isinstance(res, dict) and not _is_dict_ok(res):
                        return False
                except Exception:
                    return False

        if run_id:
            try:
                with sqlite3.connect(self.db_path) as conn:
                    run_row = conn.execute("SELECT id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
                    if run_row:
                        run_db_id = run_row[0]
                        snaps = conn.execute(
                            "SELECT sample_size FROM statistical_snapshots WHERE run_id = ?",
                            (run_db_id,),
                        ).fetchall()
                        if snaps and all(s[0] is None or s[0] == 0 for s in snaps):
                            return False
            except Exception:
                pass

        return True

    def tick(self, run_id: str):
        """Provede jeden deterministický krok pipeline a řídí joby pouze daného runu."""
        self.recovery.recover_dead_workers_and_jobs()
        self.scheduler.update_blocked_jobs()
        self._sync_research_tasks(run_id)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            run = conn.execute(
                "SELECT match_id, state, cycle, max_cycles, data_cutoff_at FROM pipeline_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if not run:
                return

            match_id = run["match_id"]
            state = run["state"]
            cycle = int(run["cycle"])
            max_cycles = int(run["max_cycles"])

            raw_cutoff = run["data_cutoff_at"] if "data_cutoff_at" in run.keys() else None
            run_cutoff_dt = None
            if raw_cutoff:
                try:
                    run_cutoff_dt = parse_to_utc(raw_cutoff)
                except Exception:
                    run_cutoff_dt = None

            jobs = conn.execute(
                "SELECT id, job_type, status, result_json, payload_json "
                "FROM jobs WHERE match_id = ? AND run_id = ? ORDER BY id",
                (match_id, run_id),
            ).fetchall()

        terminal = {JobStatus.SUCCESS, JobStatus.FAILED, JobStatus.CANCELLED}

        if state == MatchState.DISCOVERY:
            research_jobs = [j for j in jobs if j["job_type"] in ("RESEARCH", "STATISTICS")]
            if research_jobs and all(j["status"] in terminal for j in research_jobs):
                if self._are_all_required_jobs_successful(run_id) and any(j["status"] == JobStatus.SUCCESS for j in research_jobs):
                    self.state_machine.transition_to(
                        run_id, MatchState.COLLECTING, "Research tasks complete"
                    )
                    self.state_machine.transition_to(
                        run_id, MatchState.NORMALIZING, "Research evidence collected"
                    )
                    self.state_machine.transition_to(
                        run_id, MatchState.CALCULATING, "Data normalized"
                    )
                else:
                    self.state_machine.transition_to(
                        run_id, MatchState.UNRESOLVED, "Research produced no usable result or required job failed"
                    )
            return

        if state == MatchState.COLLECTING:
            research_jobs = [j for j in jobs if j["job_type"] in ("RESEARCH", "STATISTICS")]
            if research_jobs and all(j["status"] in terminal for j in research_jobs):
                if self._are_all_required_jobs_successful(run_id) and any(j["status"] == JobStatus.SUCCESS for j in research_jobs):
                    self.state_machine.transition_to(run_id, MatchState.NORMALIZING, "Research evidence collected")
                    self.state_machine.transition_to(run_id, MatchState.CALCULATING, "Data normalized")
                else:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Research produced no usable result or required job failed")
            return

        if state == MatchState.CALCULATING:
            statistics_jobs = [j for j in jobs if j["job_type"] == "STATISTICS"]
            if statistics_jobs and all(j["status"] in terminal for j in statistics_jobs):
                stat_success = any(j["status"] == JobStatus.SUCCESS for j in statistics_jobs)
                if stat_success and self._is_statistics_data_sufficient(jobs, run_id=run_id):
                    match_ident = self._get_match_identity_from_id(match_id, data_cutoff_at=run_cutoff_dt)
                    self.state_machine.transition_to(run_id, MatchState.ANALYZING, "Statistics ready")
                    existing_ai = next((j for j in jobs if j["job_type"] == "AI_ANALYSIS"), None)
                    if not existing_ai:
                        cutoff_str = match_ident.data_cutoff_at.isoformat() if match_ident and match_ident.data_cutoff_at else None
                        self.queue.create_job(
                            "AI_ANALYSIS",
                            match_id,
                            {
                                "phase": "analysis",
                                "run_id": run_id,
                                "match_id": match_id,
                                "run_db_id": self._get_run_db_id(run_id),
                                "cycle": cycle,
                                "db_path": self.db_path,
                                "data_cutoff_at": cutoff_str,
                                "cutoff_datetime": cutoff_str,
                                "cutoff": cutoff_str,
                                "match": {
                                    "match_id": match_id,
                                    "home_team": match_ident.home_team if match_ident else "",
                                    "away_team": match_ident.away_team if match_ident else "",
                                    "competition": match_ident.competition if match_ident else "",
                                    "scheduled_at": match_ident.scheduled_at.isoformat() if match_ident else "",
                                    "data_cutoff_at": cutoff_str,
                                    "cutoff_datetime": cutoff_str,
                                    "cutoff": cutoff_str,
                                    "venue": match_ident.venue if match_ident else None,
                                } if match_ident else None,
                            },
                            priority=JobPriority.HIGH,
                            run_id=run_id,
                        )
                else:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Statistics failed or produced insufficient data")
            return

        if state == MatchState.ANALYZING:
            ai_jobs_all = [j for j in jobs if j["job_type"] == "AI_ANALYSIS"]
            latest_ai = ai_jobs_all[-1] if ai_jobs_all else None
            ai_job = latest_ai if latest_ai is not None and latest_ai["status"] == JobStatus.SUCCESS else None
            failed_ai = latest_ai if latest_ai is not None and latest_ai["status"] in (JobStatus.FAILED, JobStatus.CANCELLED) else None
            if ai_job:
                ai_res = json.loads(ai_job["result_json"]) if ai_job["result_json"] else {}
                match_ident = self._get_match_identity_from_id(match_id, data_cutoff_at=run_cutoff_dt)
                run_db_id = self._get_run_db_id(run_id)
                self.state_machine.transition_to(run_id, MatchState.AUDITING, "AI Analysis complete")
                existing_audit = next((j for j in reversed(jobs) if j["job_type"] == "AUDIT" and j["id"] > ai_job["id"]), None)
                if not existing_audit:
                    cutoff_str = match_ident.data_cutoff_at.isoformat() if match_ident and match_ident.data_cutoff_at else None
                    self.queue.create_job(
                        "AUDIT",
                        match_id,
                        {
                            "match_id": match_id,
                            "ai_analysis": ai_res,
                            "run_id": run_id,
                            "run_db_id": run_db_id,
                            "data_cutoff_at": cutoff_str,
                            "cutoff_datetime": cutoff_str,
                            "cutoff": cutoff_str,
                            "cycle": cycle,
                            "db_path": self.db_path,
                        },
                        priority=JobPriority.CRITICAL,
                        run_id=run_id,
                    )
            elif failed_ai:
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "AI Analysis job failed")
            return

        if state == MatchState.AUDITING:
            audit_jobs_all = [j for j in jobs if j["job_type"] == "AUDIT"]
            audit_job = audit_jobs_all[-1] if audit_jobs_all else None
            if audit_job is None:
                return
            ai_all = [j for j in jobs if j["job_type"] == "AI_ANALYSIS"]
            if ai_all and audit_job["id"] < ai_all[-1]["id"]:
                return  # waiting for audit of the newest AI analysis
            if audit_job["status"] in (JobStatus.FAILED, JobStatus.CANCELLED):
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Audit job failed")
                return
            if audit_job["status"] != JobStatus.SUCCESS:
                return

            if not audit_job["result_json"]:
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Audit job completed without result_json")
                return

            try:
                audit_res = json.loads(audit_job["result_json"])
            except Exception as e:
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, f"Failed to parse audit result_json: {e}")
                return

            if not isinstance(audit_res, dict) or not audit_res:
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Audit result_json is empty")
                return

            audit_status = audit_res.get("status")
            audit_score = audit_res.get("audit_score", 1.0)
            audit_issues = audit_res.get("issues", []) if isinstance(audit_res, dict) else []

            has_critical_cutoff = any(
                iss.get("type") in ("cutoff_missing", "cutoff_violation") and iss.get("severity") == "CRITICAL"
                for iss in audit_issues
            )

            if audit_status in {"AUDIT_COMPLETE", "PASS", "OK", "COMPLETED"}:
                if run_cutoff_dt is None:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Pipeline cannot complete because per-run data_cutoff_at is missing or invalid")
                elif has_critical_cutoff:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Audit contains critical cutoff issue")
                elif audit_score is not None and float(audit_score) < 0.3:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, f"Audit score too low ({audit_score})")
                else:
                    readiness = self.coverage_engine.evaluate_run(run_id, self._get_run_db_id(run_id))
                    if not readiness.ready:
                        reasons = ", ".join(readiness.blocking_reasons)
                        if cycle < max_cycles:
                            self.state_machine.transition_to(run_id, MatchState.RESEARCHING, f"Coverage check failed ({reasons}) - cycle {cycle}")
                            match_ident = self._get_match_identity_from_id(match_id, data_cutoff_at=run_cutoff_dt)
                            if match_ident:
                                task_reqs = self._coverage_repair_tasks(
                                    run_id, cycle, reasons, readiness.missing_domains, match_ident,
                                    research_jobs_by_domain=self._latest_research_jobs_by_domain(run_id))
                                self._dispatch_research_tasks(task_reqs, match_id, run_id, match_ident)
                        else:
                            self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, f"Coverage check failed and max cycles reached: {reasons}")
                    else:
                        self.state_machine.transition_to(run_id, MatchState.FINALIZING, "Audit and coverage check passed")
                        if self._are_all_jobs_completed(run_id):
                            self.state_machine.transition_to(run_id, MatchState.COMPLETED, "Pipeline successful")
            elif audit_status == "RESEARCH_REQUIRED":
                if cycle < max_cycles:
                    self.state_machine.transition_to(run_id, MatchState.RESEARCHING, f"Research required - cycle {cycle}")
                    required_research = audit_res.get("required_research") or audit_res.get("research_jobs") or []
                    if not required_research:
                        required_research = [{"domain": "GENERAL", "reason": "audit_required"}]

                    match_ident = self._get_match_identity_from_id(match_id, data_cutoff_at=run_cutoff_dt)
                    if match_ident:
                        task_reqs = []
                        for item in required_research:
                            domain = str(item.get("domain") or "GENERAL")
                            task_type = str(item.get("job_type") or "FACT_COLLECTION")
                            if task_type not in ("FACT_COLLECTION", "STAT_COLLECTION", "NEWS_COLLECTION"):
                                task_type = "FACT_COLLECTION"
                            desc = str(item.get("description") or item.get("reason") or f"Audit repair for {domain}")
                            prio = int(item.get("priority", 80))
                            task_uuid = f"REPAIR-{run_id}-{cycle}-{uuid.uuid4().hex[:6]}"
                            task_reqs.append(TaskRequirement(
                                task_uuid=task_uuid,
                                domain=domain,
                                task_type=task_type,
                                description=desc,
                                priority=prio,
                                required=False,
                                capabilities_required=["RESEARCH"],
                            ))
                        self._dispatch_research_tasks(task_reqs, match_id, run_id, match_ident)
                    else:
                        for item in required_research:
                            self.queue.create_job(
                                "RESEARCH",
                                match_id,
                                {**item, "run_id": run_id, "cycle": cycle},
                                priority=JobPriority.HIGH,
                                run_id=run_id,
                            )
                else:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, f"Max cycles ({max_cycles}) reached")
            else:
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, f"Audit finished with status: {audit_status}")
            return

        if state == MatchState.RESEARCHING:
            all_research = [j for j in jobs if j["job_type"] == "RESEARCH"]
            repair_jobs = [j for j in all_research if self._is_repair_job(j, run_id, cycle)]
            if repair_jobs:
                research_jobs = repair_jobs if all(j["status"] in terminal for j in repair_jobs) else []
            else:
                research_jobs = [j for j in all_research if j["status"] in terminal]
            if research_jobs:
                match_ident = self._get_match_identity_from_id(match_id, data_cutoff_at=run_cutoff_dt)
                cutoff_str = match_ident.data_cutoff_at.isoformat() if match_ident and match_ident.data_cutoff_at else None
                self.state_machine.transition_to(run_id, MatchState.REANALYZING, "Research data collected")
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute(
                        "UPDATE pipeline_runs SET cycle = cycle + 1, updated_at = ? WHERE run_id = ?",
                        (datetime.now(timezone.utc).isoformat(), run_id),
                    )
                    conn.commit()
                self.queue.create_job(
                    "AI_ANALYSIS",
                    match_id,
                    {
                        "phase": "re_analysis",
                        "run_id": run_id,
                        "match_id": match_id,
                        "run_db_id": self._get_run_db_id(run_id),
                        "cycle": cycle + 1,
                        "db_path": self.db_path,
                        "data_cutoff_at": cutoff_str,
                        "cutoff_datetime": cutoff_str,
                        "cutoff": cutoff_str,
                        "match": {
                            "match_id": match_id,
                            "home_team": match_ident.home_team if match_ident else "",
                            "away_team": match_ident.away_team if match_ident else "",
                            "competition": match_ident.competition if match_ident else "",
                            "scheduled_at": match_ident.scheduled_at.isoformat() if match_ident else "",
                            "data_cutoff_at": cutoff_str,
                            "cutoff_datetime": cutoff_str,
                            "cutoff": cutoff_str,
                            "venue": match_ident.venue if match_ident else None,
                        } if match_ident else None,
                    },
                    priority=JobPriority.HIGH,
                    run_id=run_id,
                )
                self.state_machine.transition_to(run_id, MatchState.ANALYZING, "Re-running AI Analysis")
            return

        if state == MatchState.FINALIZING and self._are_all_jobs_completed(run_id):
            if run_cutoff_dt is None:
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Finalizing failed because per-run data_cutoff_at is missing or invalid")
            elif not self._are_all_required_jobs_successful(run_id):
                self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, "Finalizing failed because required jobs were failed or cancelled")
            else:
                readiness = self.coverage_engine.evaluate_run(run_id, self._get_run_db_id(run_id))
                if readiness.ready:
                    self.state_machine.transition_to(run_id, MatchState.COMPLETED, "All jobs completed and coverage passed")
                else:
                    self.state_machine.transition_to(run_id, MatchState.UNRESOLVED, f"Finalizing failed coverage check: {', '.join(readiness.blocking_reasons)}")

    RETRIABLE_REASON_CODES = {"EMPTY_SEARCH", "ENGINE_OUTAGE", "SOURCE_FETCH_ERROR"}
    SKIP_REASON_CODES = {"LEGITIMATE_NOT_FOUND"}
    ALTERNATE_SOURCE_REASON_CODES = {"SOURCE_POLICY"}

    @staticmethod
    def _classify_repair_strategy(job: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Klasifikuje opravnou strategii z důvodu předchozího výsledku (TODO bod 7).

        Technické chyby enginu → BACKOFF (omezený backoff existujícího jobu),
        nerelevantní výsledky → QUERY_VARIANT (rotace dotazů), nedostupný zdroj →
        ALTERNATE_SOURCE (vynechat selhané vydavatele), LEGITIMATE_NOT_FOUND →
        SKIP (retry nepomůže, běh poctivě skončí UNRESOLVED s konkrétním důvodem)."""
        if not job:
            return {"strategy": "QUERY_VARIANT", "attempt_number": 1, "avoid_sources": [],
                    "reason_code": None, "job_id": None, "attempts": 0, "exhausted": False}
        result: Dict[str, Any] = {}
        raw_result = job.get("result_json")
        if raw_result:
            try:
                result = json.loads(raw_result) if isinstance(raw_result, str) else dict(raw_result)
            except Exception:
                result = {}
        reason = str(result.get("reason_code") or "")
        status = str(job.get("status") or "")
        attempts = int(job.get("attempts") or 0)
        max_attempts = int(job.get("max_attempts") or 3)
        job_id = job.get("job_id")
        base = {"reason_code": reason or None, "job_id": job_id, "attempts": attempts, "exhausted": False}
        if reason in MasterOrchestrator.SKIP_REASON_CODES:
            return {**base, "strategy": "SKIP", "attempt_number": attempts + 1, "avoid_sources": []}
        if reason in MasterOrchestrator.RETRIABLE_REASON_CODES or (not reason and status in ("FAILED", "CANCELLED")):
            if attempts >= max_attempts:
                return {**base, "strategy": "SKIP", "attempt_number": attempts, "avoid_sources": [],
                        "exhausted": True}
            return {**base, "strategy": "BACKOFF", "attempt_number": attempts + 1, "avoid_sources": []}
        avoid: List[str] = []
        if reason in MasterOrchestrator.ALTERNATE_SOURCE_REASON_CODES:
            samples = ((result.get("diagnostics") or {}).get("sources") or {}).get("crawl_error_samples") or []
            registry = _PublisherRegistry()
            for sample in samples:
                url = str(sample).split(" ", 1)[0]
                publisher = registry.get_publisher_id(url) if url else ""
                if publisher and publisher not in avoid:
                    avoid.append(publisher)
            return {**base, "strategy": "ALTERNATE_SOURCE", "attempt_number": attempts + 1,
                    "avoid_sources": avoid}
        return {**base, "strategy": "QUERY_VARIANT", "attempt_number": attempts + 1, "avoid_sources": []}

    def _latest_research_jobs_by_domain(self, run_id: str) -> Dict[str, Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT job_id, status, attempts, max_attempts, payload_json, result_json FROM jobs "
                "WHERE run_id = ? AND job_type = 'RESEARCH' ORDER BY id",
                (run_id,),
            ).fetchall()
        by_domain: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except Exception:
                continue
            domain = str(payload.get("domain") or "")
            if domain:
                by_domain[domain] = dict(row)
        return by_domain

    def _rearm_research_job_backoff(self, job_id: str, attempts: int) -> bool:
        delay = min(300, 60 * (2 ** max(0, attempts - 1)))
        next_attempt = (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status='RETRY', next_attempt_at=?, worker_id=NULL, finished_at=NULL "
                "WHERE job_id=? AND status IN ('FAILED','CANCELLED') AND attempts < max_attempts",
                (next_attempt, job_id),
            )
            conn.commit()
            return cursor.rowcount > 0

    def _coverage_repair_tasks(self, run_id: str, cycle: int, reasons: str, missing_domains: List[str],
                               match_ident: MatchIdentity,
                               research_jobs_by_domain: Optional[Dict[str, Dict[str, Any]]] = None) -> List[TaskRequirement]:
        """Opravné tasky při neúspěšné coverage se strategií dle diagnostiky (bod 7).

        Chybějící povinná doména se znovu spustí s rotovanými dotazy (QUERY_VARIANT)
        nebo s vynecháním selhaných vydavatelů (ALTERNATE_SOURCE); technické chyby
        enginu dostanou omezený backoff přes existující job (BACKOFF) a domény s
        důkazně chybějícími informacemi (LEGITIMATE_NOT_FOUND) i vyčerpané retry se
        znovu nespouštějí – běh poctivě skončí UNRESOLVED s konkrétním důvodem."""
        if research_jobs_by_domain is None:
            research_jobs_by_domain = self._latest_research_jobs_by_domain(run_id)
        tasks: List[TaskRequirement] = []
        for domain in missing_domains or []:
            if domain in ("STATISTICS", "GENERAL"):
                continue
            classification = self._classify_repair_strategy(research_jobs_by_domain.get(domain))
            if classification["strategy"] == "SKIP":
                continue
            if classification["strategy"] == "BACKOFF" and classification["job_id"]:
                self._rearm_research_job_backoff(classification["job_id"], classification["attempts"])
                continue
            task_type = "NEWS_COLLECTION" if domain.startswith(("TEAM_PROFILE", "ABSENCES_")) else "FACT_COLLECTION"
            subject = (match_ident.home_team_id if domain.endswith("_HOME")
                       else match_ident.away_team_id if domain.endswith("_AWAY") else None)
            tasks.append(TaskRequirement(
                task_uuid=f"REPAIR-COVERAGE-{run_id}-{cycle}-{uuid.uuid4().hex[:6]}",
                domain=domain,
                task_type=task_type,
                description=f"Opakuj research domény {domain} (chybějící coverage, strategie {classification['strategy']}): {reasons}",
                priority=90,
                required=False,
                capabilities_required=["SEARCH", "CRAWL"],
                subject_team_id=subject,
                repair_strategy=classification["strategy"],
                attempt_number=classification["attempt_number"],
                avoid_sources=classification["avoid_sources"],
            ))
        tasks.append(TaskRequirement(
            task_uuid=f"REPAIR-COVERAGE-{run_id}-{cycle}-{uuid.uuid4().hex[:6]}",
            domain="GENERAL",
            task_type="FACT_COLLECTION",
            description=f"Repair research for missing coverage: {reasons}",
            priority=80,
            required=False,
            capabilities_required=["RESEARCH"],
        ))
        return tasks

    @staticmethod
    def _is_repair_job(job, run_id: str, cycle: int) -> bool:
        try:
            payload = json.loads(job["payload_json"] or "{}")
        except Exception:
            return False
        tuid = str(payload.get("task_uuid") or "")
        if tuid.startswith((f"REPAIR-{run_id}-{cycle}-", f"REPAIR-COVERAGE-{run_id}-{cycle}-")):
            return True
        return payload.get("cycle") == cycle

    def _sync_research_tasks(self, run_id: str) -> None:
        """Mirror terminal job outcomes into research_tasks that no worker closed (e.g. STATISTICS)."""
        with sqlite3.connect(self.db_path, timeout=30) as conn:
            for job_status, task_status in (("SUCCESS", "SUCCESS"), ("FAILED", "FAILED"), ("CANCELLED", "FAILED")):
                conn.execute(
                    "UPDATE research_tasks SET status=?, updated_at=CURRENT_TIMESTAMP "
                    "WHERE run_id=? AND status IN ('PLANNED','QUEUED','BLOCKED','RUNNING') "
                    "AND job_id IN (SELECT job_id FROM jobs WHERE run_id=? AND status=?)",
                    (task_status, run_id, run_id, job_status),
                )

    def _get_run_db_id(self, run_id: str) -> int:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            raise KeyError(run_id)
        return int(row[0])

    def _are_all_jobs_completed(self, run_id: str) -> bool:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT status FROM jobs WHERE run_id = ?",
            (run_id,),
        )
        rows = cursor.fetchall()
        conn.close()
        if not rows:
            return False
        terminal = {JobStatus.SUCCESS, JobStatus.FAILED, JobStatus.CANCELLED}
        return all(row["status"] in terminal for row in rows)

    def _are_all_required_jobs_successful(self, run_id: str) -> bool:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, job_type, status, payload_json FROM jobs WHERE run_id = ?",
            (run_id,),
        )
        rows = cursor.fetchall()
        conn.close()
        if not rows:
            return False

        has_statistics_success = any(
            row["job_type"] == "STATISTICS" and row["status"] == JobStatus.SUCCESS
            for row in rows
        )
        for row in rows:
            status = row["status"]
            payload = {}
            if row["payload_json"]:
                try:
                    payload = json.loads(row["payload_json"])
                except Exception:
                    pass

            is_required = payload.get("required", True)
            if is_required and status != JobStatus.SUCCESS and not (
                has_statistics_success and row["job_type"] == "RESEARCH"
            ):
                return False
        return True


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
