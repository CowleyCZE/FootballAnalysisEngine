"""TODO 24: deduplikace duplicitnich paru (stejny tym a den) pri importu historie."""
import csv
import sqlite3

from scripts.import_history_csv import import_csv
from app.database.schema import initialize_database
from app.statistics.history_audit import audit_history


def _write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "home_team", "away_team", "FTHG", "FTAG"])
        writer.writerows(rows)


def _count_matches(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]


def _kickoff(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT scheduled_at, kickoff_time_known FROM matches").fetchall()


def test_same_pair_same_day_with_and_without_time_merges(tmp_path):
    db = tmp_path / "football.db"
    csv_path = tmp_path / "history.csv"
    _write_csv(csv_path, [
        ["2026-12-05", "AC Sparta Praha", "FK Mlada Boleslav", "2", "1"],
        ["2026-12-05 17:00", "AC Sparta Praha", "FK Mlada Boleslav", "2", "1"],
    ])
    inserted, skipped, _missing, merged = import_csv(csv_path, db, "Chance Liga", "Europe/Prague")
    assert (inserted, skipped) == (2, 0)
    assert merged == 1
    assert _count_matches(db) == 1
    scheduled_at, kickoff_known = _kickoff(db)[0]
    assert kickoff_known == 1
    assert "16:00" in scheduled_at  # 17:00 Prague -> 16:00 UTC


def test_exact_duplicate_rows_stay_single_match(tmp_path):
    db = tmp_path / "football.db"
    csv_path = tmp_path / "history.csv"
    row = ["2026-12-05 17:00", "AC Sparta Praha", "FK Mlada Boleslav", "2", "1"]
    _write_csv(csv_path, [row, row])
    inserted, _skipped, _missing, merged = import_csv(csv_path, db, "Chance Liga", "Europe/Prague")
    assert inserted == 2
    assert merged == 0
    assert _count_matches(db) == 1


def test_same_pair_different_days_not_merged(tmp_path):
    db = tmp_path / "football.db"
    csv_path = tmp_path / "history.csv"
    _write_csv(csv_path, [
        ["2026-12-05 17:00", "AC Sparta Praha", "FK Mlada Boleslav", "2", "1"],
        ["2026-12-06 17:00", "AC Sparta Praha", "FK Mlada Boleslav", "1", "1"],
    ])
    _inserted, _skipped, _missing, merged = import_csv(csv_path, db, "Chance Liga", "Europe/Prague")
    assert merged == 0
    assert _count_matches(db) == 2


def test_audit_reports_match_ids_for_exact_duplicates(tmp_path):
    db = tmp_path / "football.db"
    initialize_database(str(db))
    with sqlite3.connect(db) as conn:
        home = conn.execute(
            "INSERT INTO teams(name, normalized_name) VALUES ('AC Sparta Praha', 'ac sparta praha')"
        ).lastrowid
        away = conn.execute(
            "INSERT INTO teams(name, normalized_name) VALUES ('FK Mlada Boleslav', 'fk mlada boleslav')"
        ).lastrowid
        for _ in range(2):
            conn.execute(
                "INSERT INTO matches(home_team_id,away_team_id,competition,scheduled_at,status) VALUES (?,?,?,?,'RESOLVED')",
                (home, away, "Chance Liga", "2026-12-05T16:00:00+00:00"),
            )
    report = audit_history(str(db))
    duplicates = report["issues"]["duplicates"]["duplicate_pairs_same_kickoff"]
    assert duplicates["count"] == 1
    sample = duplicates["samples"][0]
    assert sample["count"] == 2
    assert sample["match_ids"] and "," in sample["match_ids"]
