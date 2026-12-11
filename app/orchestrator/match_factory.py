"""Factory pro zakládání zápasů a načtení MatchIdentity (TODO split orchestrator.py).

Bloky vyřezeny z původního orchestrator.py beze změny logiky — přesunuty
byte-identicky; přístup k DB zůstává přes self.db_path mixinu.
"""
import sqlite3
from datetime import datetime
from typing import Optional

from app.database.team_identity import canonical_team_key, get_or_create_team
from app.orchestrator.match_resolver import parse_to_utc
from app.orchestrator.models import MatchIdentity


def get_or_create_match(
    db_path: str,
    home_team: str,
    away_team: str,
    competition: str,
    scheduled_at: datetime,
    venue: Optional[str] = None,
    kickoff_time_known: bool = False,
    kickoff_time_source: Optional[str] = None,
) -> int:
    """Technická validace a přímé vytvoření/načtení zápasu se stavem RESOLVED."""
    if not home_team or not str(home_team).strip():
        raise ValueError("Domácí tým (home_team) nesmí být prázdný.")
    if not away_team or not str(away_team).strip():
        raise ValueError("Hostující tým (away_team) nesmí být prázdný.")
    if not competition or not str(competition).strip():
        raise ValueError("Soutěž (competition) nesmí být prázdná.")
    if not isinstance(scheduled_at, datetime):
        raise ValueError("Čas zápasu (scheduled_at) musí být platný datetime.")

    home_clean = str(home_team).strip()
    away_clean = str(away_team).strip()
    comp_clean = str(competition).strip()

    # TODO bod 51: sjednocená normalizace jmen přes canonical_team_key (stejná jako
    # v team_identity / research) — "Sigma Olomouc" a "SK Sigma Olomouc" jsou tatáž identita.
    home_norm = canonical_team_key(home_clean)
    away_norm = canonical_team_key(away_clean)
    comp_norm = " ".join(comp_clean.lower().split())

    # Edge case: stejný tým proti sobě (přes kanonický klíč — i přes klubové předpony
    # jako "SK"/"FK"). Ochrana před smysluplně neplatným zápasem.
    if home_norm and away_norm and home_norm == away_norm:
        raise ValueError(
            f"Domácí a hostující tým jsou stejný tým ('{home_clean}') — zápas nelze vytvořit."
        )

    with sqlite3.connect(db_path, timeout=30) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        cursor = conn.cursor()

        home_id = get_or_create_team(conn, home_clean, comp_clean)
        away_id = get_or_create_team(conn, away_clean, comp_clean)

        # Get or create competition
        row = cursor.execute(
            "SELECT id FROM competitions WHERE lower(name) = ?", (comp_norm,)
        ).fetchone()
        if row:
            comp_id = int(row["id"])
        else:
            cursor.execute(
                "INSERT OR IGNORE INTO competitions (name) VALUES (?)",
                (comp_clean,),
            )
            row = cursor.execute(
                "SELECT id FROM competitions WHERE lower(name) = ?", (comp_norm,)
            ).fetchone()
            comp_id = int(row["id"]) if row else int(cursor.lastrowid)

        scheduled_iso = scheduled_at.isoformat()

        # Check existing match
        match_row = cursor.execute(
            """
            SELECT id FROM matches
            WHERE home_team_id = ? AND away_team_id = ? AND scheduled_at = ?
        """,
            (home_id, away_id, scheduled_iso),
        ).fetchone()

        if match_row:
            match_id = int(match_row["id"])
            cursor.execute(
                "UPDATE matches SET status = 'RESOLVED', competition = ?, competition_id = ?, venue=COALESCE(?,venue), kickoff_time_known=MAX(kickoff_time_known,?), kickoff_time_source=CASE WHEN ? THEN COALESCE(?,kickoff_time_source) ELSE kickoff_time_source END WHERE id = ?",
                (comp_clean, comp_id, venue, int(kickoff_time_known), int(kickoff_time_known), kickoff_time_source, match_id),
            )
        else:
            cursor.execute(
                """
                INSERT INTO matches (home_team_id, away_team_id, competition_id, competition, scheduled_at, status, venue, kickoff_time_known, kickoff_time_source)
                VALUES (?, ?, ?, ?, ?, 'RESOLVED', ?, ?, ?)
            """,
                (home_id, away_id, comp_id, comp_clean, scheduled_iso, venue, int(kickoff_time_known), kickoff_time_source if kickoff_time_known else None),
            )
            match_id = int(cursor.lastrowid)

        conn.commit()
        return match_id


class MatchFactoryMixin:
    """Mixin MasterOrchestrator: načtení MatchIdentity z DB."""

    def _get_match_identity_from_id(self, match_id: int, data_cutoff_at: Optional[datetime] = None) -> Optional[MatchIdentity]:
        """Načte MatchIdentity z databáze na základě match_id."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        try:
            cursor.execute("""
                SELECT m.id as match_id, m.home_team_id, m.away_team_id,
                       m.competition_id, m.scheduled_at, m.venue, m.status,
                       th.name as home_team, ta.name as away_team, COALESCE(c.name, m.competition, '') as competition
                FROM matches m
                LEFT JOIN teams th ON m.home_team_id = th.id
                LEFT JOIN teams ta ON m.away_team_id = ta.id
                LEFT JOIN competitions c ON m.competition_id = c.id
                WHERE m.id = ?
            """, (match_id,))
            row = cursor.fetchone()
            if not row:
                return None

            match_status = row["status"] if ("status" in row.keys() and row["status"]) else None
            if match_status != "RESOLVED":
                cursor.execute("UPDATE matches SET status='RESOLVED' WHERE id=?", (match_id,))
                conn.commit()
                match_status = "RESOLVED"

            scheduled_str = row["scheduled_at"]
            if not scheduled_str:
                return None
            try:
                scheduled_dt = parse_to_utc(scheduled_str)
            except Exception:
                return None

            cutoff_dt = None
            if data_cutoff_at is not None:
                cutoff_dt = parse_to_utc(data_cutoff_at)

            return MatchIdentity(
                match_id=row["match_id"],
                home_team_id=row["home_team_id"],
                away_team_id=row["away_team_id"],
                competition_id=row["competition_id"],
                home_team=row["home_team"] or f"Team_{row['home_team_id']}",
                away_team=row["away_team"] or f"Team_{row['away_team_id']}",
                competition=row["competition"] or "Unknown Competition",
                scheduled_at=scheduled_dt,
                data_cutoff_at=cutoff_dt,
                venue=row["venue"] if "venue" in row.keys() else None,
                status=match_status,
            )
        finally:
            conn.close()
