# -*- coding: utf-8 -*-
"""Interaktivní vstupy a validace pro menu (vytaženo z menu.py, TODO 35).

Modul nepracuje s databází – volby běhů předává menu.py jako hotový seznam.
"""
import sqlite3
import sys
from datetime import datetime, timezone
from typing import List, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None  # type: ignore
    sys.exit("Je vyžadován Python 3.9+ (zoneinfo).")

DEFAULT_TZ = "Europe/Prague"


def input_required(prompt: str) -> str:
    while True:
        value = input(prompt).strip()
        if value:
            return value
        print("  ! Hodnota nesmí být prázdná, zkuste to znovu.")


def parse_datetime(text: str, tz_name: str) -> datetime:
    """Parsuje 'DD.MM.YYYY HH:MM' nebo 'YYYY-MM-DD HH:MM' a převádí na UTC."""
    text = text.strip()
    dt = None
    for fmt in ("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M",
                "%d.%m.%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%d.%m.%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue

    if dt is None:
        raise ValueError("Neplatný formát data a času (očekáváno DD.MM.YYYY HH:MM nebo YYYY-MM-DD HH:MM).")

    try:
        tz = ZoneInfo(tz_name)
    except Exception as e:
        raise ValueError(f"Neplatné časové pásmo '{tz_name}': {e}")
    return dt.replace(tzinfo=tz).astimezone(timezone.utc)


def select_match(prompt: str = "Zadejte ID zápasu: ") -> Optional[int]:
    raw = input(prompt).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        print("  ! Neplatné ID (očekáváno celé číslo).")
        return None


def select_run(prompt: str = "Vyberte běh (číslo, Run ID nebo ID zápasu): ",
               runs: Optional[List[sqlite3.Row]] = None) -> Optional[sqlite3.Row]:
    if not runs:
        print("  (Žádný zápas nemá spuštěnou analýzu.)")
        return None

    raw = input(prompt).strip()
    if not raw:
        return None

    # 1. Přímá shoda podle run_id
    for r in runs:
        if r["run_id"] == raw:
            return r

    # 2. Přímá shoda podle pořadového čísla v seznamu (1..N)
    if raw.isdigit():
        val = int(raw)
        if 1 <= val <= len(runs):
            return runs[val - 1]

    # 3. Pokud bylo zadáno ID zápasu
    if raw.isdigit():
        match_id = int(raw)
        match_runs = [r for r in runs if r["match_id"] == match_id]
        if match_runs:
            if len(match_runs) == 1:
                return match_runs[0]
            print(f"\n  Pro zápas #{match_id} existuje {len(match_runs)} běhů:")
            for idx, r in enumerate(match_runs, 1):
                label = f"{r['home_team'] or '?'} vs {r['away_team'] or '?'}"
                st = r['started_at'][:19] if r['started_at'] else '?'
                print(f"    [{idx}] Run ID: {r['run_id']} | Stav: {r['state']} | Start: {st}")
            sub = input(f"  Vyberte konkrétní běh [1-{len(match_runs)}, Enter=nejnovější]: ").strip()
            if not sub:
                return match_runs[0]
            if sub.isdigit() and 1 <= int(sub) <= len(match_runs):
                return match_runs[int(sub) - 1]

    print("  ! Neplatná volba běhu.")
    return None
