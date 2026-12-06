"""TODO 10 \u2013 audit xG: pokryt\u00ed podle t\u00fdmu/sez\u00f3ny/strany, definice, zdroje, duplicity, chyb\u011bj\u00edc\u00ed hodnoty, cutoff."""
import json
import sqlite3

import pytest

from app.database.schema import initialize_database
from app.statistics.xg_audit import main, xg_audit


@pytest.fixture
def audit_db(tmp_path):
    path = str(tmp_path / "xg.db")
    initialize_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES "
                     "(1,'Alpha','alpha'),(2,'Beta','beta'),(3,'Gamma','gamma'),(4,'Delta','delta')")
        matches = [
            (1, 1, 2, "2025-08-10T15:00:00", "2025", 2, 1, 1.5, 0.8, 1.5, 0.8, 1.2, 0.7, None, None, "csv_import"),
            (2, 3, 4, "2025-08-11T15:00:00", "2025", 0, 0, 0.9, 1.1, None, None, None, None, None, None, "csv_import"),
            (3, 2, 3, "2025-08-17T15:00:00", "2025", 1, 0, 0.0, 1.3, 1.3, 0.0, 0.0, 1.0, None, None, "understat"),
            (4, 1, 3, "2026-08-09T15:00:00", "2026", 2, 2, 1.1, 1.0, 1.2, 1.3, None, None, 0.9, 0.8, "understat"),
            (5, 4, 1, "2026-08-16T15:00:00", "2026", 0, 1, None, None, None, None, None, None, None, None, None),
            (6, 2, 4, "2026-08-23T15:00:00", "2026", 3, 1, 2.0, 0.5, 2.2, 0.6, None, None, 1.8, 0.4, "understat"),
        ]
        for m in matches:
            conn.execute(
                "INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at, season) "
                "VALUES (?, 'Liga', ?, ?, ?, ?)", (m[0], m[1], m[2], m[3], m[4]))
            conn.execute(
                "INSERT INTO match_statistics(match_id, home_goals, away_goals, home_xg, away_xg, home_xga, "
                "away_xga, home_npxg, away_npxg, home_gs_adj_xg, away_gs_adj_xg, xg_metric_definition) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (m[0], m[5], m[6], m[7], m[8], m[9], m[10], m[11], m[12], m[13], m[14], m[15]))
        observations = [
            ("2025-08-10", "Liga", "2025", 1, 2, 1.5, 0.8, "history_csv"),
            ("2026-08-09", "Liga", "2026", 1, 3, 1.1, 1.0, "srcA"),
            ("2026-08-09", "Liga", "2026", 1, 3, 1.2, 0.9, "srcB"),
            ("2024-08-01", "Liga", "2024", 2, 3, 0.8, 0.9, "srcA"),
            ("2026-08-10", "Cup", "2026", 2, 4, 1.0, 1.0, "srcC"),
        ]
        for o in observations:
            conn.execute(
                "INSERT INTO match_xg_observations(match_date, competition, season, home_team_id, away_team_id, "
                "home_xg, away_xg, source_file) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", o)
    return path


def test_coverage_by_season_team_and_side(audit_db):
    report = xg_audit(audit_db)
    overall = report["coverage"]["overall"]
    assert overall["played"] == 6 and overall["with_xg"] == 5
    assert overall["coverage"] == 0.8333
    seasons = report["coverage"]["by_season"]
    assert seasons["2025"]["with_xg"] == 3 and seasons["2025"]["played"] == 3
    assert seasons["2026"]["with_xg"] == 2 and seasons["2026"]["played"] == 3
    assert seasons["2025"]["away_side_coverage"] == 1.0
    alpha = report["coverage"]["by_team"]["Alpha"]
    assert alpha["home"]["played"] == 2 and alpha["home"]["with_xg"] == 2
    assert alpha["away"]["played"] == 1 and alpha["away"]["with_xg"] == 0
    assert alpha["away"]["coverage"] == 0.0


def test_definitions_and_mixed_seasons(audit_db):
    report = xg_audit(audit_db)
    assert report["definitions"] == {"understat": 3, "csv_import": 2}
    assert report["mixed_definition_seasons"] == {
        "2025": {"csv_import": 2, "understat": 1},
    }
    assert any("2025" in p and "normalizac" in p for p in report["problems"])


def test_advanced_metrics_report_missing_not_zero(audit_db):
    report = xg_audit(audit_db)
    advanced = report["advanced_metrics"]
    assert advanced["matches_with_xg"] == 5
    assert advanced["npxg"] == {"present": 2, "missing": 3, "coverage": 0.4}
    assert advanced["gs_adj_xg"] == {"present": 2, "missing": 3, "coverage": 0.4}
    assert advanced["xga"] == {"present": 4, "missing": 1, "coverage": 0.8}
    assert any("chyb\u011bj\u00edc\u00ed" in p for p in report["problems"])


def test_suspicious_zero_xg_flagged(audit_db):
    report = xg_audit(audit_db)
    assert report["suspicious_zero_xg"] == [
        {"match_id": 3, "scheduled_at": "2025-08-17T15:00:00"}]
    assert any("xG p\u0159esn\u011b 0" in p for p in report["problems"])


def test_observation_sources_duplicates_and_overlap(audit_db):
    report = xg_audit(audit_db)
    obs = report["observations"]
    assert obs["n"] == 5
    assert obs["sources"] == {"srcA": 2, "history_csv": 1, "srcB": 1, "srcC": 1}
    assert obs["duplicate_fixtures"] == [
        {"match_date": "2026-08-09", "home_team_id": 1, "away_team_id": 3, "sources": ["srcA", "srcB"]}]
    assert obs["overlap_with_statistics"] == 2
    assert any("v\u00edce zdroj\u016f" in p for p in report["problems"])
    assert any("duplikuje" in p for p in report["problems"])


def test_cutoff_limits_matches_and_observations(audit_db):
    report = xg_audit(audit_db, cutoff="2025-12-31")
    overall = report["coverage"]["overall"]
    assert overall["played"] == 3 and overall["with_xg"] == 3
    assert overall["period"]["to"].startswith("2025-08-17")
    assert report["observations"]["n"] == 2
    assert report["observations"]["duplicate_fixtures"] == []
    assert report["observations"]["overlap_with_statistics"] == 1

def test_competition_filter(audit_db):
    report = xg_audit(audit_db, competition="Cup")
    assert report["coverage"]["overall"]["played"] == 0
    assert report["observations"]["n"] == 1
    assert report["observations"]["sources"] == {"srcC": 1}


def test_missing_db_and_missing_tables(tmp_path):
    assert "error" in xg_audit(str(tmp_path / "missing.db"))
    empty = str(tmp_path / "empty.db")
    sqlite3.connect(empty).close()
    report = xg_audit(empty)
    assert "matches" in report["error"]


def test_main_writes_report_and_handles_error(audit_db, tmp_path, capsys):
    report_path = tmp_path / "xg_audit_report.json"
    assert main(["--db", audit_db, "--report", str(report_path)]) == 0
    with open(report_path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    assert data["coverage"]["overall"]["played"] == 6
    out = capsys.readouterr().out
    assert "Audit xG" in out
    assert main(["--db", str(tmp_path / "missing.db"), "--report", str(tmp_path / "x.json")]) == 2
