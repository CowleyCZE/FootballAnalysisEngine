import json
import sqlite3

import pytest

from app.database.schema import initialize_database
from app.orchestrator.orchestrator import MasterOrchestrator


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "summary.db")
    initialize_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams (id, name, normalized_name) VALUES (1, 'Home FC', 'home fc')")
        conn.execute("INSERT INTO teams (id, name, normalized_name) VALUES (2, 'Away FC', 'away fc')")
        conn.execute("INSERT INTO matches (id, home_team_id, away_team_id, competition, scheduled_at, status) "
                     "VALUES (10, 1, 2, 'L', '2026-11-04T17:00:00+00:00', 'RESOLVED')")
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (1, 'RUN-1', 'RUNNING', '2026-11-02T10:00:00Z')")
        conn.execute("INSERT INTO pipeline_runs(run_id, match_id, state, cycle, max_cycles, started_at, updated_at, error_text) "
                     "VALUES ('RUN-1', 10, 'UNRESOLVED', 2, 3, '2026-11-02T10:00:00Z', '2026-11-02T11:00:00Z', "
                     "'Research produced no usable result')")
    return path


def _job(path, job_id, job_type, status, payload=None, result=None, attempts=0, error_text=None):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO jobs(job_id, run_id, match_id, job_type, status, attempts, payload_json, result_json, error_text) "
            "VALUES (?, 'RUN-1', 10, ?, ?, ?, ?, ?, ?)",
            (job_id, job_type, status, attempts,
             json.dumps(payload) if payload is not None else None,
             json.dumps(result) if result is not None else None,
             error_text))


def _task(path, idx, domain, status, required=1):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO research_tasks(run_id, run_db_id, match_id, task_uuid, domain, task_type, description, "
            "required, priority, capabilities_json, data_cutoff_at, home_team, away_team, competition, scheduled_at, status) "
            "VALUES ('RUN-1', 1, 10, ?, ?, 'NEWS_COLLECTION', 't', ?, 50, '[]', '2026-11-02T12:00:00Z', "
            "'Home FC', 'Away FC', 'L', '2026-11-04T17:00:00Z', ?)",
            (f"U{idx}", domain, required, status))


def test_summary_counts_jobs_by_type_and_status_with_denominators(db):
    _job(db, "J1", "RESEARCH", "SUCCESS")
    _job(db, "J2", "RESEARCH", "FAILED", attempts=2, error_text="boom")
    _job(db, "J3", "RESEARCH", "RETRY", attempts=1)
    _job(db, "J4", "STATISTICS", "SUCCESS")
    _job(db, "J5", "AI_ANALYSIS", "PENDING")

    summary = MasterOrchestrator(db_path=db).build_run_summary("RUN-1")

    assert summary["counts"] == {"matches": 1, "runs_for_match": 1, "jobs": 5, "research_tasks": 0}
    assert summary["jobs_by_type"]["RESEARCH"]["total"] == 3
    assert summary["jobs_by_type"]["RESEARCH"]["statuses"] == {"SUCCESS": 1, "FAILED": 1, "RETRY": 1}
    assert summary["jobs_by_type"]["STATISTICS"]["statuses"] == {"SUCCESS": 1}
    assert summary["cycle"] == 2
    assert summary["max_cycles"] == 3
    assert summary["unresolved"]["is_unresolved"] is True
    assert summary["unresolved"]["reason"] == "Research produced no usable result"


def test_summary_collects_research_reason_codes_and_required_jobs(db):
    _job(db, "J1", "RESEARCH", "SUCCESS", payload={"required": True},
         result={"status": "NO_RESULT", "reason_code": "LEGITIMATE_NOT_FOUND", "retriable": False})
    _job(db, "J2", "RESEARCH", "FAILED", payload={"required": True}, attempts=3, error_text="boom")
    _job(db, "J3", "STATISTICS", "SUCCESS", payload={"required": True})
    _job(db, "J4", "AI_ANALYSIS", "FAILED", payload={"required": False}, error_text="no key")

    summary = MasterOrchestrator(db_path=db).build_run_summary("RUN-1")

    assert summary["research_reason_codes"] == [
        {"reason_code": "LEGITIMATE_NOT_FOUND", "retriable": False, "result_status": "NO_RESULT"}
    ]
    items = summary["required_jobs"]["items"]
    assert len(items) == 1
    assert items[0]["job_type"] == "RESEARCH"
    assert items[0]["status"] == "FAILED"
    assert items[0]["accepted"] is True
    assert items[0]["attempts"] == 3
    assert items[0]["error_text"] == "boom"
    assert all(item["job_type"] != "AI_ANALYSIS" for item in items)


def test_summary_domain_coverage_of_required_research_tasks(db):
    _task(db, 1, "TEAM_PROFILE_HOME", "SUCCESS")
    _task(db, 2, "TEAM_PROFILE_AWAY", "NO_RESULT")
    _task(db, 3, "GENERAL", "SUCCESS", required=0)

    summary = MasterOrchestrator(db_path=db).build_run_summary("RUN-1")

    assert summary["counts"]["research_tasks"] == 3
    assert summary["domains"]["total"] == 3
    assert summary["domains"]["required_tasks"] == 2
    assert summary["domains"]["required_tasks_successful"] == 1
    assert summary["domains"]["by_domain"]["TEAM_PROFILE_AWAY"]["statuses"] == {"NO_RESULT": 1}
    assert summary["domains"]["by_domain"]["TEAM_PROFILE_AWAY"]["required"] == 1
    assert summary["domains"]["by_domain"]["GENERAL"]["required"] == 0


def test_summary_counts_runs_per_match_and_handles_unknown_run(db):
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (2, 'RUN-2', 'RUNNING', '2026-11-03T10:00:00Z')")
        conn.execute("INSERT INTO pipeline_runs(run_id, match_id, state, cycle, max_cycles, started_at, updated_at) "
                     "VALUES ('RUN-2', 10, 'DISCOVERY', 0, 3, '2026-11-03T10:00:00Z', '2026-11-03T10:05:00Z')")

    orchestrator = MasterOrchestrator(db_path=db)
    summary = orchestrator.build_run_summary("RUN-1")
    assert summary["counts"]["runs_for_match"] == 2

    summary2 = orchestrator.build_run_summary("RUN-2")
    assert summary2["unresolved"]["is_unresolved"] is False
    assert summary2["unresolved"]["reason"] is None

    assert orchestrator.build_run_summary("UNKNOWN") == {}
    assert orchestrator.build_run_summary("") == {}
