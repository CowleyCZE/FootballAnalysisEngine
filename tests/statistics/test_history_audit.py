import sqlite3
from datetime import datetime, timezone

import pytest

from app.database.schema import initialize_database
from app.statistics.history_audit import audit_history, check_cutoff_boundary


CUTOFF = "2026-10-15T12:00:00+00:00"
KICKOFF = "2026-10-16T18:00:00+00:00"


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "audit.db")
    initialize_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1,'Alpha','alpha'),(2,'Beta','beta')")
        conn.execute("INSERT INTO competitions(id, name) VALUES (1, 'Liga')")
        conn.execute("INSERT INTO matches(id, competition_id, season, home_team_id, away_team_id, scheduled_at, status) "
                     "VALUES (10, 1, '2026/27', 1, 2, ?, 'RESOLVED')", (KICKOFF,))
    return path


def _match(db, match_id, home, away, scheduled=KICKOFF, competition_id=1, season="2026/27", status="RESOLVED"):
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO matches(id, competition_id, season, home_team_id, away_team_id, scheduled_at, status) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (match_id, competition_id, season, home, away, scheduled, status))


def _stats(db, match_id, home_goals=1, away_goals=0):
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO match_statistics(match_id, home_goals, away_goals) VALUES (?, ?, ?)",
                     (match_id, home_goals, away_goals))


def test_clean_database_reports_no_issues(db):
    _stats(db, 10)
    report = audit_history(db)
    assert report["clean"] is True
    assert report["totals"]["matches"] == 1
    assert report["totals"]["history_rows"] == 1
    for section in report["issues"].values():
        assert all(part["count"] == 0 for part in section.values())


def test_detects_duplicate_matches(db):
    _match(db, 11, 1, 2, scheduled="2026-10-01T18:00:00+00:00")
    _match(db, 12, 1, 2, scheduled="2026-10-01T18:00:00+00:00")
    _match(db, 13, 1, 2, scheduled="2026-10-02T18:00:00+00:00")
    _match(db, 14, 1, 2, scheduled="2026-10-02T20:15:00+00:00")
    report = audit_history(db)
    dup = report["issues"]["duplicates"]
    assert dup["duplicate_pairs_same_kickoff"]["count"] == 1
    assert dup["duplicate_pairs_same_day"]["count"] == 2
    assert report["clean"] is False


def test_detects_team_reference_issues(db):
    _match(db, 11, 1, 1)
    _match(db, 12, 1, 999)
    report = audit_history(db)
    refs = report["issues"]["team_references"]
    assert refs["home_equals_away"]["count"] == 1
    assert refs["missing_team_rows"]["samples"][0]["match_id"] == 12


def test_detects_score_and_orphan_anomalies(db):
    _match(db, 11, 1, 2)
    _stats(db, 11, home_goals=-1)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO match_statistics(match_id, home_goals, away_goals) VALUES (9999, 2, 1)")
    report = audit_history(db)
    scores = report["issues"]["scores"]
    assert scores["negative_goals"]["samples"][0]["match_id"] == 11
    assert scores["orphaned_statistics"]["samples"][0]["match_id"] == 9999


def test_detects_missing_competition_and_naive_kickoff(db):
    _match(db, 11, 1, 2, scheduled="2026-10-01T18:00:00+00:00", competition_id=None, season=None)
    _match(db, 12, 1, 2, scheduled="2026-10-02 18:00:00")
    _stats(db, 12)
    report = audit_history(db)
    assert report["issues"]["competitions"]["missing_competition"]["count"] == 1
    tz = report["issues"]["timezones"]
    assert tz["naive_kickoff_time"]["samples"][0]["match_id"] == 12
    assert tz["null_or_unparseable_kickoff"]["count"] == 0


def test_detects_alias_pointing_to_multiple_teams(db):
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO team_aliases(alias_name, normalized_alias, team_id) VALUES ('Alfa', 'alfa', 1)")
        conn.execute("INSERT INTO team_aliases(alias_name, normalized_alias, team_id) VALUES ('Alfa', 'alfa beta', 2)")
    report = audit_history(db)
    assert report["issues"]["aliases"]["alias_points_to_multiple_teams"]["count"] == 1


def test_cutoff_boundary_flags_post_cutoff_and_kickoff_rows():
    cutoff = datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)
    kickoff = datetime(2026, 10, 16, 18, 0, tzinfo=timezone.utc)
    rows = [
        {"match_id": 1, "scheduled_at": "2026-10-14T18:00:00+00:00"},
        {"match_id": 2, "scheduled_at": "2026-10-15T13:00:00+00:00"},
        {"match_id": 3, "scheduled_at": "2026-10-16T19:00:00+00:00"},
        {"match_id": 4, "scheduled_at": "not-a-date"},
    ]
    result = check_cutoff_boundary(rows, cutoff, kickoff)
    assert result["rows_checked"] == 4
    assert result["after_cutoff"]["samples"][0]["match_id"] == 2
    assert result["at_or_after_kickoff"]["samples"][0]["match_id"] == 3
    assert result["unparseable"]["samples"][0]["match_id"] == 4
    assert result["clean"] is False


def test_prediction_cutoff_audit_proves_no_leakage(db):
    _match(db, 11, 1, 2, scheduled="2026-10-14T18:00:00+00:00")
    _match(db, 12, 2, 1, scheduled="2026-10-10T18:00:00+00:00")
    _match(db, 13, 1, 2, scheduled="2026-10-16T20:00:00+00:00")
    _stats(db, 11)
    _stats(db, 12)
    _stats(db, 13)

    report = audit_history(db, target_match_id=10, cutoff_datetime=CUTOFF)
    audit = report["cutoff_audit"]
    assert audit["found"] is True
    assert audit["clean"] is True
    assert audit["sources"]["recent_matches_team_1"]["rows_checked"] == 2
    assert audit["sources"]["recent_matches_team_1"]["after_cutoff"]["count"] == 0
    assert audit["sources"]["league_matches"]["rows_checked"] == 2
    assert all(s["clean"] for s in audit["sources"].values())


def test_prediction_cutoff_audit_missing_target(db):
    report = audit_history(db, target_match_id=4242, cutoff_datetime=CUTOFF)
    assert report["cutoff_audit"]["found"] is False
