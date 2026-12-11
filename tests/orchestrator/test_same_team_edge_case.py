"""Edge case: domácí a hostující tým jsou stejný tým (get_or_create_match)."""
import sqlite3

import pytest

from app.database.connection import init_database_schema
from app.orchestrator.orchestrator import get_or_create_match
from datetime import datetime, timezone


@pytest.fixture
def fresh_db(tmp_path):
    db_file = tmp_path / "edge_football.db"
    init_database_schema(str(db_file))
    return str(db_file)


def _ko() -> datetime:
    return datetime(2027, 1, 30, 14, 0, tzinfo=timezone.utc)


def test_same_team_name_rejected(tmp_path):
    # Kontrola musí proběhnout ještě před přístupem k databázi.
    with pytest.raises(ValueError, match="stejný tým"):
        get_or_create_match(str(tmp_path / "neexistuje.db"), "Sparta Praha",
                            "Sparta Praha", "Chance Liga", _ko())


def test_same_team_case_whitespace_rejected(fresh_db):
    with pytest.raises(ValueError, match="stejný tým"):
        get_or_create_match(fresh_db, "Sparta Praha",
                            "  sparta   PRAHA ", "Chance Liga", _ko())


def test_different_teams_still_created(fresh_db):
    match_id = get_or_create_match(fresh_db, "Sparta Praha", "Sigma Olomouc",
                                   "Chance Liga", _ko())
    with sqlite3.connect(fresh_db) as conn:
        row = conn.execute(
            "SELECT home_team_id, away_team_id FROM matches WHERE id = ?",
            (match_id,),
        ).fetchone()
    assert row is not None
    assert row[0] != row[1]
