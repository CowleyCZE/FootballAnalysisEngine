"""Dispatch research tasků a jobů do fronty (TODO split orchestrator.py).

Bloky vyřezeny z původního orchestrator.py beze změny logiky — přesunuty
byte-identicky; mixin používá self.db_path a self.queue z MasterOrchestrator.
"""
import json
import sqlite3
import uuid
from typing import List

from app.orchestrator.models import MatchIdentity, TaskRequirement


_TASK_TYPE_TO_JOB_TYPE = {
    "FACT_COLLECTION": "RESEARCH",
    "STAT_COLLECTION": "STATISTICS",
    "NEWS_COLLECTION": "RESEARCH",
}


class TaskDispatcherMixin:
    """Mixin MasterOrchestrator: persist tasků + jobů v jedné transakci."""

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
