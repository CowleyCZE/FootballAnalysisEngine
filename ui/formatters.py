# -*- coding: utf-8 -*-
"""Formátování tabulek a výpisů pro menu (vytaženo z menu.py, TODO 35)."""
import json
import sqlite3
import textwrap
from datetime import datetime, timedelta, timezone
from typing import Any, List


def print_matches(rows: List[sqlite3.Row]) -> None:
    if not rows:
        print("\n  (Žádné zápasy v databázi.)")
        return
    print(f"\n  {'ID':<5} {'Domácí':<22} {'Hostující':<22} {'Soutěž':<20} {'Datum a čas':<20} {'Stav':<10}")
    print("  " + "-" * 100)
    for r in rows:
        # SQLite allows nullable legacy values, and LEFT JOIN can produce a
        # missing team name.  Convert to strings before applying width specs:
        # formatting None with '<22' raises TypeError in Python.
        values = (
            r["id"],
            r["home_team"] or "?",
            r["away_team"] or "?",
            r["competition"] or "?",
            r["scheduled_at"] or "?",
            r["status"] or "?",
        )
        match_id, home, away, competition, scheduled_at, status = values
        print(f"  {match_id:<5} {home:<22} {away:<22} "
              f"{competition:<20} {scheduled_at:<20} {status:<10}")


def _print_worker_status(conn: sqlite3.Connection) -> None:
    """Krátký stavový řádek: aktivní workery a čekající joby ve frontě (TODO audit bod 17)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    workers = conn.execute(
        "SELECT COUNT(*) FROM workers WHERE status IN ('IDLE', 'BUSY') AND last_heartbeat >= ?",
        (cutoff,),
    ).fetchone()[0]
    queued = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status IN ('PENDING', 'RETRY')"
    ).fetchone()[0]
    print(f"  Stav: aktivní workery: {workers} | čekající joby: {queued}")
    if workers == 0:
        print("  ! Žádný aktivní worker – spusťte scripts/run_worker.py, jinak analýza počká ve frontě.")


def _print_analysis_block(title: str, payload: Any, max_chars: int = 4000) -> None:
    """Vypíše položky analýzy jako přehledné odrážky se zalamováním (místo surového json.dumps)."""
    print(f"  {title}:")
    if isinstance(payload, dict):
        entries = list(payload.items())
    elif isinstance(payload, (list, tuple)):
        entries = [("", item) for item in payload]
    else:
        entries = [("", payload)]
    printed = 0
    for key, value in entries:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
        text = " ".join(str(text).split())
        label = f"{key}: " if key else ""
        bullet = textwrap.fill(f"{label}{text}", width=100,
                               initial_indent="    - ", subsequent_indent="      ")
        if printed + len(bullet) > max_chars:
            print("    … (výpis zkrácen)")
            break
        print(bullet)
        printed += len(bullet)
