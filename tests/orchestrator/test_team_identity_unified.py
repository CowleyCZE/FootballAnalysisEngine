# -*- coding: utf-8 -*-
"""Sjednocená normalizace identit týmů (TODO bod 51, 12. 12. 2026).

"Sigma Olomouc" a "SK Sigma Olomouc" musí mapovat na stejnou identitu
(kanonický klíč) — a stejné kluby v get_or_create_match se musí odmítnout.
"""
from datetime import datetime, timezone

import pytest

from app.database.connection import init_database_schema
from app.database.team_identity import canonical_team_key, get_or_create_team, resolve_team_key
from app.orchestrator.orchestrator import get_or_create_match


def _ko():
    return datetime(2027, 1, 30, 14, 0, tzinfo=timezone.utc)


def test_sigma_with_and_without_prefix_same_key():
    assert resolve_team_key("Sigma Olomouc") == resolve_team_key("SK Sigma Olomouc")
    assert canonical_team_key("SK Sigma Olomouc") == "sigma olomouc"


def test_same_team_rejected_even_with_club_prefix(tmp_path):
    db = str(tmp_path / "ident.db")
    init_database_schema(db)
    with pytest.raises(ValueError, match="stejn"):
        get_or_create_match(db, "Sigma Olomouc", "SK Sigma Olomouc",
                            "Chance Liga", _ko())


def test_same_identity_resolves_to_one_team_row(tmp_path):
    db = str(tmp_path / "ident2.db")
    init_database_schema(db)
    with __import__("sqlite3").connect(db) as conn:
        id1 = get_or_create_team(conn, "Sigma Olomouc", "Chance Liga")
        id2 = get_or_create_team(conn, "SK Sigma Olomouc", "Chance Liga")
    assert id1 == id2
