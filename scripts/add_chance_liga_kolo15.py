# -*- coding: utf-8 -*-
"""Přidá 8 zápasů 15. kola Chance Ligy (21.–22. 11. 2026, Tipsport Megatipovačka).

Idempotentní: opakované spuštění zápasy jen znovu označí RESOLVED, duplicity nevznikají.
Týmy prochází kanonickou identitou (config/team_aliases.yaml), takže se nezakládají duplicity.
Názvy soutěže se přebírá z DB (pokud už existuje soutěž obsahující "chance"), jinak "Chance Liga".

Použití (z kořene repozitáře):
    python scripts/add_chance_liga_kolo15.py            # jen vloží zápasy
    python scripts/add_chance_liga_kolo15.py --analyze  # vloží a spustí analýzu (cutoff = nyní UTC)
"""
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.orchestrator.orchestrator import MasterOrchestrator, get_or_create_match  # noqa: E402

DB_PATH = str(ROOT / "database" / "football.db")
TZ = ZoneInfo("Europe/Prague")

FIXTURES = [
    ("Mladá Boleslav", "Zlín", "2026-11-21 15:00"),
    ("Baník Ostrava", "Teplice", "2026-11-21 15:00"),
    ("Sigma Olomouc", "Slavia Praha", "2026-11-21 15:00"),
    ("Artis Brno", "Jablonec", "2026-11-21 15:00"),
    ("Bohemians 1905", "Viktoria Plzeň", "2026-11-21 18:00"),
    ("Pardubice", "Zbrojovka Brno", "2026-11-22 13:00"),
    ("Slovácko", "Hradec Králové", "2026-11-22 15:00"),
    ("Sparta Praha", "Slovan Liberec", "2026-11-22 18:00"),
]


def competition_name() -> str:
    with sqlite3.connect(DB_PATH) as conn:
        for (name,) in conn.execute("SELECT name FROM competitions"):
            if name and "chance" in name.lower():
                return name
    return "Chance Liga"


def main() -> None:
    analyze = "--analyze" in sys.argv
    competition = competition_name()
    print(f"Soutěž: {competition}")
    ids = []
    for home, away, local in FIXTURES:
        kickoff = datetime.strptime(local, "%Y-%m-%d %H:%M").replace(tzinfo=TZ).astimezone(timezone.utc)
        match_id = get_or_create_match(DB_PATH, home, away, competition, kickoff)
        ids.append(match_id)
        print(f"  #{match_id}: {home} – {away}, {kickoff.isoformat()}")
    if analyze:
        orch = MasterOrchestrator(db_path=DB_PATH)
        cutoff = datetime.now(timezone.utc)
        for match_id in ids:
            print(f"  analýza #{match_id}: run {orch.start_pipeline(match_id, data_cutoff_at=cutoff)}")

    with sqlite3.connect(DB_PATH) as conn:
        print("\nKontrola (týmy v DB):")
        for row in conn.execute(
            "SELECT m.id, th.name, ta.name, m.scheduled_at, m.status FROM matches m "
            "JOIN teams th ON th.id=m.home_team_id JOIN teams ta ON ta.id=m.away_team_id "
            "WHERE m.id IN (%s) ORDER BY m.scheduled_at, m.id" % ",".join("?" * len(ids)), ids
        ):
            print("  ", row)


if __name__ == "__main__":
    main()
