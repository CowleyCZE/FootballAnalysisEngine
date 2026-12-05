import json
import sqlite3
from datetime import datetime, timezone

import pytest

from app.database.schema import initialize_database
from app.orchestrator.models import MatchIdentity
from app.orchestrator.orchestrator import MasterOrchestrator


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "repair_strategy.db")
    initialize_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1,'Alpha','alpha'),(2,'Beta','beta')")
        conn.execute("INSERT INTO matches(id, home_team_id, away_team_id, competition, scheduled_at, status) "
                     "VALUES (10, 1, 2, 'Liga', '2026-11-04T17:00:00+00:00', 'RESOLVED')")
    return path


@pytest.fixture
def ident():
    return MatchIdentity(match_id=10, home_team_id=1, away_team_id=2, home_team="Alpha",
                         away_team="Beta", competition="Liga",
                         scheduled_at=datetime(2026, 11, 4, 17, tzinfo=timezone.utc))


def _job(db, job_id, domain, status, result=None, attempts=0, max_attempts=3):
    payload = {"domain": domain, "task_uuid": f"TASK-10-{domain}"}
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO jobs(job_id, run_id, match_id, job_type, status, attempts, max_attempts, "
            "payload_json, result_json) VALUES (?, 'RUN', 10, 'RESEARCH', ?, ?, ?, ?, ?)",
            (job_id, status, attempts, max_attempts,
             json.dumps(payload), json.dumps(result) if result is not None else None))


def test_classification_strategies():
    classify = MasterOrchestrator._classify_repair_strategy
    assert classify(None)["strategy"] == "QUERY_VARIANT"
    engine = classify({"status": "FAILED", "attempts": 1, "max_attempts": 3,
                       "result_json": json.dumps({"reason_code": "ENGINE_OUTAGE", "retriable": True})})
    assert engine["strategy"] == "BACKOFF"
    exhausted = classify({"status": "FAILED", "attempts": 3, "max_attempts": 3,
                          "result_json": json.dumps({"reason_code": "EMPTY_SEARCH", "retriable": True})})
    assert exhausted["strategy"] == "SKIP" and exhausted["exhausted"] is True
    content = classify({"status": "SUCCESS", "attempts": 1, "max_attempts": 3,
                        "result_json": json.dumps({"status": "NO_RESULT",
                                                   "reason_code": "INSUFFICIENT_EVIDENCE"})})
    assert content["strategy"] == "QUERY_VARIANT" and content["attempt_number"] == 2
    legit = classify({"status": "SUCCESS", "attempts": 1, "max_attempts": 3,
                      "result_json": {"reason_code": "LEGITIMATE_NOT_FOUND"}})
    assert legit["strategy"] == "SKIP"
    policy = classify({"status": "SUCCESS", "attempts": 1, "max_attempts": 3,
                       "result_json": {"reason_code": "SOURCE_POLICY",
                                       "diagnostics": {"sources": {"crawl_error_samples": [
                                           "https://www.idnes.cz/a (403)"]}}}})
    assert policy["strategy"] == "ALTERNATE_SOURCE"
    assert "idnes.cz" in policy["avoid_sources"]


def test_engine_error_rearms_existing_job_instead_of_duplicate(db, ident):
    _job(db, "J-PROFILE", "TEAM_PROFILE_HOME", "FAILED",
         result={"reason_code": "ENGINE_OUTAGE", "retriable": True}, attempts=1)
    orchestrator = MasterOrchestrator(db_path=db)
    tasks = orchestrator._coverage_repair_tasks(
        "RUN", 1, "chybi TEAM_PROFILE_HOME", ["TEAM_PROFILE_HOME"], ident)
    assert [t.domain for t in tasks] == ["GENERAL"]
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT status, next_attempt_at FROM jobs WHERE job_id='J-PROFILE'").fetchone()
    assert row[0] == "RETRY"
    assert row[1] is not None


def test_content_reason_creates_query_variant_task(db, ident):
    _job(db, "J-PROFILE", "TEAM_PROFILE_HOME", "SUCCESS",
         result={"status": "NO_RESULT", "reason_code": "INSUFFICIENT_EVIDENCE"}, attempts=1)
    orchestrator = MasterOrchestrator(db_path=db)
    tasks = orchestrator._coverage_repair_tasks(
        "RUN", 2, "chybi TEAM_PROFILE_HOME", ["TEAM_PROFILE_HOME"], ident)
    by_domain = {t.domain: t for t in tasks}
    repair = by_domain["TEAM_PROFILE_HOME"]
    assert repair.repair_strategy == "QUERY_VARIANT"
    assert repair.attempt_number == 2
    assert repair.subject_team_id == 1
    assert repair.task_uuid.startswith("REPAIR-COVERAGE-RUN-2-")


def test_source_policy_carries_avoid_publishers(db, ident):
    _job(db, "J-PROFILE", "TEAM_PROFILE_HOME", "SUCCESS",
         result={"reason_code": "SOURCE_POLICY",
                 "diagnostics": {"sources": {"crawl_error_samples": [
                     "https://www.idnes.cz/a (403)", "https://sport.cz/b (timeout)"]}}}, attempts=1)
    orchestrator = MasterOrchestrator(db_path=db)
    tasks = orchestrator._coverage_repair_tasks(
        "RUN", 1, "chybi TEAM_PROFILE_HOME", ["TEAM_PROFILE_HOME"], ident)
    repair = next(t for t in tasks if t.domain == "TEAM_PROFILE_HOME")
    assert repair.repair_strategy == "ALTERNATE_SOURCE"
    assert "idnes.cz" in repair.avoid_sources
    assert "sport.cz" in repair.avoid_sources


def test_legitimate_not_found_skips_repair(db, ident):
    _job(db, "J-PROFILE", "TEAM_PROFILE_HOME", "SUCCESS",
         result={"status": "NO_RESULT", "reason_code": "LEGITIMATE_NOT_FOUND"}, attempts=1)
    orchestrator = MasterOrchestrator(db_path=db)
    tasks = orchestrator._coverage_repair_tasks(
        "RUN", 2, "chybi TEAM_PROFILE_HOME", ["TEAM_PROFILE_HOME"], ident)
    assert [t.domain for t in tasks] == ["GENERAL"]


def test_dispatch_puts_strategy_into_payload(db, ident):
    _job(db, "J-PROFILE", "TEAM_PROFILE_HOME", "SUCCESS",
         result={"status": "NO_RESULT", "reason_code": "INSUFFICIENT_EVIDENCE"}, attempts=1)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (1, 'RUN', 'RUNNING', '2026-11-01T10:00:00Z')")
    orchestrator = MasterOrchestrator(db_path=db)
    tasks = orchestrator._coverage_repair_tasks(
        "RUN", 2, "chybi TEAM_PROFILE_HOME", ["TEAM_PROFILE_HOME"], ident)
    job_ids = orchestrator._dispatch_research_tasks(tasks, 10, "RUN", ident)
    assert job_ids
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT payload_json FROM jobs WHERE job_id=?", (job_ids[0],)).fetchone()
    payload = json.loads(row[0])
    assert payload["repair_strategy"] == "QUERY_VARIANT"
    assert payload["attempt_number"] == 2
    assert payload["avoid_sources"] == []
