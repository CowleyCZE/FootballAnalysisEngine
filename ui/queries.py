# -*- coding: utf-8 -*-
"""DB dotazy a SQL přístup pro menu (vytaženo z menu.py, TODO 35).

Funkce berou `db_path` jako parametr – menu.py jej předává za běhu,
takže testy mohou přepnout databázi přes `monkeypatch.setattr(menu, "DB_PATH", ...)`.
"""
import sqlite3
from typing import List

from app.database.config import get_db_path

DB_PATH = get_db_path()


def get_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def normalize_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def get_or_create_team(cursor: sqlite3.Cursor, name: str) -> int:
    """TODO 11.28: jednotná identita týmů (aliasy, kanonický klíč). Dřívější vlastní varianta zakládala duplicity
    („Zlín“ vedle „FC FASTAV Zlin“), takže zápas neměl historii ani xG."""
    from app.database.team_identity import get_or_create_team as canonical_get_or_create_team
    return canonical_get_or_create_team(cursor.connection, name)


def get_or_create_competition(cursor: sqlite3.Cursor, name: str) -> int:
    norm = normalize_name(name)
    # SQLite's built-in lower() is ASCII-only, so it does not reliably match
    # Czech names containing uppercase accented characters (for example Č).
    rows = cursor.execute("SELECT id, name FROM competitions").fetchall()
    for row in rows:
        if normalize_name(row["name"]) == norm:
            return int(row["id"])

    # Ignore a concurrent insert racing between the lookup and insert, then
    # resolve the canonical row using the same Unicode-aware normalization.
    cursor.execute("INSERT OR IGNORE INTO competitions (name) VALUES (?)", (name.strip(),))
    if cursor.rowcount:
        return int(cursor.lastrowid)
    rows = cursor.execute("SELECT id, name FROM competitions").fetchall()
    for row in rows:
        if normalize_name(row["name"]) == norm:
            return int(row["id"])
    raise sqlite3.IntegrityError(f"Soutěž '{name}' již existuje, ale nelze ji načíst.")


def list_matches(db_path: str) -> List[sqlite3.Row]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("""
            SELECT m.id, m.status, m.scheduled_at, m.competition,
                   th.name AS home_team, ta.name AS away_team
            FROM matches m
            LEFT JOIN teams th ON m.home_team_id = th.id
            LEFT JOIN teams ta ON m.away_team_id = ta.id
            ORDER BY m.scheduled_at, m.id
        """).fetchall()
    finally:
        conn.close()
    return rows


def list_all_pipeline_runs(db_path: str) -> List[sqlite3.Row]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("""
            SELECT p.run_id, p.match_id, p.state, p.cycle, p.max_cycles,
                   p.started_at, p.updated_at, p.finished_at, p.error_text,
                   th.name AS home_team, ta.name AS away_team,
                   m.competition, m.scheduled_at
            FROM pipeline_runs p
            JOIN matches m ON p.match_id = m.id
            LEFT JOIN teams th ON m.home_team_id = th.id
            LEFT JOIN teams ta ON m.away_team_id = ta.id
            ORDER BY p.started_at DESC, p.id DESC
        """).fetchall()
    finally:
        conn.close()
    return rows


def list_entered_matches(db_path: str) -> List[sqlite3.Row]:
    """Zápasy zadané uživatelem = zápasy bez uloženého výsledku (importovaná historie se nenabízí)."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute("""
            SELECT m.id, m.status, m.scheduled_at, m.competition,
                   th.name AS home_team, ta.name AS away_team
            FROM matches m
            LEFT JOIN teams th ON m.home_team_id = th.id
            LEFT JOIN teams ta ON m.away_team_id = ta.id
            WHERE NOT EXISTS (SELECT 1 FROM match_statistics s WHERE s.match_id = m.id
                              AND s.home_goals IS NOT NULL AND s.away_goals IS NOT NULL)
            ORDER BY m.scheduled_at, m.id
        """).fetchall()
    finally:
        conn.close()
    return rows
