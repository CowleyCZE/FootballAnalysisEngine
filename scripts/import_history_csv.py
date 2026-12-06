#!/usr/bin/env python3
"""Import historical football results into the local SQLite database.

Accepted column aliases include football-data.co.uk (Date, HomeTeam, AwayTeam,
FTHG, FTAG) and the project's normalized names. Optional xG/xGA columns are
stored when present; missing advanced metrics remain NULL and are reported.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.database.schema import initialize_database
from app.database.team_identity import get_or_create_team


def value(row: dict[str, str], *names: str) -> str:
    normalized = {str(k).strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items()}
    for name in names:
        val = normalized.get(name.lower().replace(" ", "_"), "")
        if val != "":
            return val
    return ""


def number(text: str) -> float | None:
    if not text:
        return None
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def goals(text: str) -> int | None:
    val = number(text)
    return int(val) if val is not None and val.is_integer() else None


def parse_date(text: str, timezone_name: str) -> tuple[str, "date"]:
    text = text.strip()
    formats = ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d", "%Y-%m-%d %H:%M", "%d.%m.%Y")
    dt = None
    for fmt in formats:
        try:
            dt = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        raise ValueError(f"Neznámý formát data '{text}'")
    local_day = dt.date()
    iso = dt.replace(tzinfo=ZoneInfo(timezone_name)).astimezone(ZoneInfo("UTC")).isoformat()
    return iso, local_day


def import_csv(csv_path: Path, db_path: Path, competition: str, timezone_name: str) -> tuple[int, int, int, int]:
    initialize_database(str(db_path))
    inserted = skipped = missing_xg = merged = 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle, sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV nemá hlavičku.")
        for line, row in enumerate(reader, start=2):
            home = value(row, "home_team", "hometeam")
            away = value(row, "away_team", "awayteam")
            date = value(row, "date", "scheduled_at", "match_date")
            home_goals = goals(value(row, "home_goals", "fthg", "fthg"))
            away_goals = goals(value(row, "away_goals", "ftag", "ftag"))
            if not home or not away or not date or home_goals is None or away_goals is None:
                skipped += 1
                print(f"Přeskakuji řádek {line}: chybí týmy, datum nebo konečný výsledek.")
                continue
            scheduled_at, local_day = parse_date(date, timezone_name)
            kickoff_known = bool(re.search(r"\b\d{1,2}:\d{2}\b", date))
            home_xg = number(value(row, "home_xg", "xg_home", "hxg"))
            away_xg = number(value(row, "away_xg", "xg_away", "axg"))
            home_xga = number(value(row, "home_xga", "xga_home", "hxga"))
            away_xga = number(value(row, "away_xga", "xga_away", "axga"))
            if home_xg is None or away_xg is None:
                missing_xg += 1

            def team_id(name: str) -> int:
                return get_or_create_team(conn, name, competition)

            home_id, away_id = team_id(home), team_id(away)
            comp = conn.execute("SELECT id FROM competitions WHERE lower(name)=lower(?)", (competition,)).fetchone()
            comp_id = int(comp[0]) if comp else int(conn.execute("INSERT INTO competitions(name) VALUES (?)", (competition,)).lastrowid)
            existing = conn.execute("SELECT id FROM matches WHERE home_team_id=? AND away_team_id=? AND scheduled_at=?", (home_id, away_id, scheduled_at)).fetchone()
            if existing:
                match_id = int(existing[0])
                if kickoff_known:
                    conn.execute("UPDATE matches SET kickoff_time_known=1,kickoff_time_source=? WHERE id=?",(csv_path.name,match_id))
            else:
                # TODO 24: stejný pár týmů ve stejném místním dni je duplicita
                # (audit: duplicate_pairs_same_day) — sloučí se do existujícího zápasu;
                # čas výkopu se doplní jen, pokud ho existující záznam nemá.
                day_start = datetime.combine(local_day, datetime.min.time(), ZoneInfo(timezone_name)).astimezone(ZoneInfo("UTC")).isoformat()
                day_end = (datetime.combine(local_day, datetime.min.time(), ZoneInfo(timezone_name)) + timedelta(days=1)).astimezone(ZoneInfo("UTC")).isoformat()
                same_day = conn.execute(
                    "SELECT id, kickoff_time_known FROM matches "
                    "WHERE home_team_id=? AND away_team_id=? "
                    "AND julianday(scheduled_at)>=julianday(?) AND julianday(scheduled_at)<julianday(?) "
                    "ORDER BY id LIMIT 1",
                    (home_id, away_id, day_start, day_end),
                ).fetchone()
                if same_day:
                    match_id = int(same_day[0])
                    merged += 1
                    if kickoff_known and not same_day[1]:
                        conn.execute(
                            "UPDATE matches SET scheduled_at=?,kickoff_time_known=1,kickoff_time_source=? WHERE id=?",
                            (scheduled_at, csv_path.name, match_id),
                        )
                else:
                    match_id = int(conn.execute("""INSERT INTO matches(home_team_id,away_team_id,competition_id,competition,scheduled_at,
                        kickoff_time_known,kickoff_time_source,status) VALUES(?,?,?,?,?,?,?,'RESOLVED')""",
                    (home_id,away_id,comp_id,competition,scheduled_at,int(kickoff_known),csv_path.name if kickoff_known else None)).lastrowid)
            conn.execute("""INSERT INTO match_statistics(match_id, home_goals, away_goals, home_xg, away_xg, home_xga, away_xga)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(match_id) DO UPDATE SET home_goals=excluded.home_goals, away_goals=excluded.away_goals,
                home_xg=excluded.home_xg, away_xg=excluded.away_xg, home_xga=excluded.home_xga, away_xga=excluded.away_xga""",
                (match_id, home_goals, away_goals, home_xg, away_xg, home_xga, away_xga))
            inserted += 1
        conn.commit()
    return inserted, skipped, missing_xg, merged


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--competition", required=True)
    parser.add_argument("--timezone", default="Europe/Prague")
    parser.add_argument("--db", default="database/football.db", type=Path)
    args = parser.parse_args()
    inserted, skipped, missing_xg, merged = import_csv(args.csv, args.db, args.competition, args.timezone)
    print(f"Import dokončen: {inserted} zápasů, {skipped} přeskočených řádků, {missing_xg} zápasů bez xG, {merged} sloučených duplicit (stejný tým a den).")
    if inserted < 10:
        print("Upozornění: pro stabilnější formu a recency weighting doporučuji alespoň 10 zápasů na tým.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
