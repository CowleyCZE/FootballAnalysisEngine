"""TODO bod 21: matice statusu coverage pro chybějící profil, absenci, statistiku,
audit/konflikty a běh s omezeným researchem.

Fáze 1 rozhodnutí: profily zůstávají povinné (MIN_COVERAGE_SCORE 0,80 nezměněno).
Fáze 2 (fallback "predikce dokončena s omezeným researchem") se implementuje jen,
pokud živé měření po opravách bodů 5/20 ukáže pokrytí profilů < 0,8.
"""
import sqlite3

import pytest

from app.ai.context_builder import ContextBuilder
from app.database.schema import initialize_database
from app.orchestrator.coverage import CoverageEngine
from app.orchestrator.policies import ResearchPolicy

REQUIRED_DOMAINS = ResearchPolicy.REQUIRED_DOMAINS


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "matrix.db")
    initialize_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams (id, name, normalized_name) VALUES (1, 'Zlin', 'zlin')")
        conn.execute("INSERT INTO teams (id, name, normalized_name) VALUES (2, 'Slovacko', 'slovacko')")
        conn.execute("INSERT INTO matches (id, home_team_id, away_team_id, competition, scheduled_at, status) "
                     "VALUES (10, 1, 2, 'Chance Liga', '2026-11-07T14:00:00+00:00', 'RESOLVED')")
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (1, 'R1', 'RUNNING', '2026-11-01T10:00:00Z')")
    return path


def _task(path, idx, domain, status, required=1):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO research_tasks(id, run_id, run_db_id, match_id, task_uuid, domain, task_type, description, "
            "required, priority, capabilities_json, data_cutoff_at, home_team, away_team, competition, scheduled_at, status) "
            "VALUES (?, 'R1', 1, 10, ?, ?, 'FACT_COLLECTION', 't', ?, 50, '[]', '2026-11-01T12:00:00Z', 'Zlin', "
            "'Slovacko', 'Chance Liga', '2026-11-07T14:00:00Z', ?)",
            (idx, f"U{idx}", domain, required, status))


def _conflict(path, idx, severity="HIGH", status="OPEN"):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS research_conflicts ("
            "id INTEGER PRIMARY KEY, run_id TEXT, domain TEXT, severity TEXT, status TEXT)")
        conn.execute(
            "INSERT INTO research_conflicts(id, run_id, domain, severity, status) VALUES (?, 'R1', 'STATISTICS', ?, ?)",
            (idx, severity, status))


def _full_success(path):
    for i, domain in enumerate(REQUIRED_DOMAINS, start=1):
        _task(path, i, domain, "SUCCESS")


def test_all_required_success_is_ready(db):
    _full_success(db)
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert ready.ready
    assert ready.required_complete
    assert ready.missing_domains == []
    assert ready.blocking_reasons == []


def test_profile_no_result_blocks_like_rounds_17_18(db):
    for i, domain in enumerate(REQUIRED_DOMAINS, start=1):
        if domain == "TEAM_PROFILE_HOME":
            _task(db, i, domain, "NO_RESULT")
        else:
            _task(db, i, domain, "SUCCESS")
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert not ready.ready
    assert not ready.required_complete
    assert ready.missing_domains == ["TEAM_PROFILE_HOME"]
    assert "TEAM_PROFILE_HOME" in ready.blocking_reasons[0]


def test_successful_repair_supersedes_failed_profile(db):
    _task(db, 1, "TEAM_PROFILE_HOME", "NO_RESULT")
    for i, domain in enumerate(REQUIRED_DOMAINS[1:], start=2):
        _task(db, i, domain, "SUCCESS")
    _task(db, 50, "TEAM_PROFILE_HOME", "SUCCESS", required=0)
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert ready.ready
    assert ready.missing_domains == []


def test_absences_no_result_is_tolerated(db):
    _full_success(db)
    _task(db, 100, "ABSENCES_HOME", "NO_RESULT")
    _task(db, 101, "ABSENCES_AWAY", "NO_RESULT")
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert ready.ready
    assert ready.required_complete
    assert ready.missing_domains == []


def test_statistics_failed_blocks(db):
    for i, domain in enumerate(REQUIRED_DOMAINS, start=1):
        status = "FAILED" if domain == "STATISTICS" else "SUCCESS"
        _task(db, i, domain, status)
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert not ready.ready
    assert "STATISTICS" in ready.missing_domains
    assert "STATISTICS" in ready.blocking_reasons[0]


def test_open_critical_conflict_blocks_ready(db):
    _full_success(db)
    _conflict(db, 1, severity="CRITICAL", status="OPEN")
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert not ready.ready
    assert ready.critical_conflicts == 1
    assert ready.required_complete
    assert ready.blocking_reasons


def test_open_high_conflict_blocks_ready(db):
    _full_success(db)
    _conflict(db, 1, severity="HIGH", status="OPEN")
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert not ready.ready
    assert ready.critical_conflicts == 1


def test_resolved_conflict_does_not_block(db):
    _full_success(db)
    _conflict(db, 1, severity="CRITICAL", status="RESOLVED")
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert ready.ready


def test_low_total_coverage_with_all_required_done_stays_ready(db):
    _full_success(db)
    _task(db, 100, "HEAD_TO_HEAD", "NO_RESULT", required=0)
    _task(db, 101, "LINEUPS", "FAILED", required=0)
    _task(db, 102, "REFEREE", "NO_RESULT", required=0)
    ready = CoverageEngine(db).evaluate_run("R1", 1)
    assert ready.required_complete
    assert ready.ready


def test_limited_research_label_for_completed_run_missing_required(db):
    label, note = ContextBuilder._analysis_label(
        {"run_state": "COMPLETED", "required_fulfilled": False}, {})
    assert label != "kompletní analýza"
    assert note
