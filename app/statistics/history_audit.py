"""Read-only audit historie zápasů používaných pro predikci (TODO bod 9).

Databáze se otevírá v režimu ``mode=ro`` – audit nic neupravuje. Vrací
reprodukovatelný report: duplicity zápasů, chybné odkazy na týmy, anomálie
skóre, chybějící soutěž/sezónu, problémy časových pásem, konflikty aliasů
týmů a pro konkrétní predikci doklad, že žádný zdrojový zápas (form, H2H,
liga) nepřekračuje ``data_cutoff_at`` ani výkopový čas.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.orchestrator.match_resolver import parse_to_utc
from app.statistics.repository import StatisticsRepository

MAX_SAMPLES = 20


def _connect_ro(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    try:
        return parse_to_utc(value)
    except Exception:
        return None


def _issue(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"count": len(samples), "samples": samples[:MAX_SAMPLES]}


def _check_duplicates(conn: sqlite3.Connection) -> Dict[str, Any]:
    exact = []
    for row in conn.execute(
        "SELECT home_team_id, away_team_id, scheduled_at, COUNT(*) AS cnt, "
        "GROUP_CONCAT(id) AS match_ids FROM matches "
        "WHERE home_team_id IS NOT NULL AND away_team_id IS NOT NULL AND scheduled_at IS NOT NULL "
        "GROUP BY home_team_id, away_team_id, scheduled_at HAVING COUNT(*) > 1 ORDER BY cnt DESC"
    ):
        exact.append({"home_team_id": row["home_team_id"], "away_team_id": row["away_team_id"],
                      "scheduled_at": row["scheduled_at"], "count": row["cnt"], "match_ids": row["match_ids"]})
    same_day = []
    for row in conn.execute(
        "SELECT home_team_id, away_team_id, date(scheduled_at) AS day, COUNT(*) AS cnt, "
        "GROUP_CONCAT(id) AS match_ids FROM matches "
        "WHERE home_team_id IS NOT NULL AND away_team_id IS NOT NULL AND scheduled_at IS NOT NULL "
        "GROUP BY home_team_id, away_team_id, date(scheduled_at) HAVING COUNT(*) > 1 ORDER BY cnt DESC"
    ):
        same_day.append({"home_team_id": row["home_team_id"], "away_team_id": row["away_team_id"],
                         "day": row["day"], "count": row["cnt"], "match_ids": row["match_ids"]})
    return {"duplicate_pairs_same_kickoff": _issue(exact), "duplicate_pairs_same_day": _issue(same_day)}


def _check_team_references(conn: sqlite3.Connection) -> Dict[str, Any]:
    same_side = []
    for row in conn.execute("SELECT id, home_team_id, away_team_id FROM matches WHERE home_team_id = away_team_id"):
        same_side.append({"match_id": row["id"], "team_id": row["home_team_id"]})
    missing = []
    for row in conn.execute(
        "SELECT m.id, m.home_team_id, m.away_team_id FROM matches m "
        "LEFT JOIN teams th ON th.id = m.home_team_id LEFT JOIN teams ta ON ta.id = m.away_team_id "
        "WHERE th.id IS NULL OR ta.id IS NULL"
    ):
        missing.append({"match_id": row["id"], "home_team_id": row["home_team_id"],
                        "away_team_id": row["away_team_id"]})
    return {"home_equals_away": _issue(same_side), "missing_team_rows": _issue(missing)}


def _check_scores(conn: sqlite3.Connection) -> Dict[str, Any]:
    negative = []
    for row in conn.execute(
        "SELECT match_id, home_goals, away_goals FROM match_statistics "
        "WHERE home_goals < 0 OR away_goals < 0"
    ):
        negative.append({"match_id": row["match_id"], "home_goals": row["home_goals"],
                         "away_goals": row["away_goals"]})
    orphaned = []
    for row in conn.execute(
        "SELECT ms.match_id FROM match_statistics ms LEFT JOIN matches m ON m.id = ms.match_id WHERE m.id IS NULL"
    ):
        orphaned.append({"match_id": row["match_id"]})
    return {"negative_goals": _issue(negative), "orphaned_statistics": _issue(orphaned)}


def _match_columns(conn: sqlite3.Connection) -> set:
    return {row["name"] for row in conn.execute("PRAGMA table_info(matches)")}


def _check_competitions(conn: sqlite3.Connection) -> Dict[str, Any]:
    missing = []
    for row in conn.execute(
        "SELECT id, competition, competition_id FROM matches "
        "WHERE competition_id IS NULL AND (competition IS NULL OR TRIM(competition) = '')"
    ):
        missing.append({"match_id": row["id"], "competition": row["competition"],
                        "competition_id": row["competition_id"]})
    season_conflicts = []
    if "season" in _match_columns(conn):
        for row in conn.execute(
            "SELECT home_team_id, season, COUNT(DISTINCT COALESCE(competition_id, competition)) AS comps, "
            "GROUP_CONCAT(DISTINCT COALESCE(competition_id, competition)) AS comp_list FROM matches "
            "WHERE season IS NOT NULL AND home_team_id IS NOT NULL "
            "GROUP BY home_team_id, season HAVING COUNT(DISTINCT COALESCE(competition_id, competition)) > 1"
        ):
            season_conflicts.append({"team_id": row["home_team_id"], "season": row["season"],
                                     "competitions": row["comp_list"]})
    return {"missing_competition": _issue(missing), "team_season_multiple_competitions": _issue(season_conflicts)}


def _check_timezones(conn: sqlite3.Connection) -> Dict[str, Any]:
    null_or_unparseable = []
    naive = []
    for row in conn.execute(
        "SELECT m.id, m.scheduled_at FROM matches m JOIN match_statistics ms ON ms.match_id = m.id"
    ):
        raw = row["scheduled_at"]
        if raw is None or _parse_dt(raw) is None:
            null_or_unparseable.append({"match_id": row["id"], "scheduled_at": raw})
            continue
        stripped = str(raw).strip()
        tail = stripped[10:]
        if not (stripped.endswith("Z") or "+" in tail or "-" in tail):
            naive.append({"match_id": row["id"], "scheduled_at": raw})
    return {"null_or_unparseable_kickoff": _issue(null_or_unparseable), "naive_kickoff_time": _issue(naive)}


def _check_aliases(conn: sqlite3.Connection) -> Dict[str, Any]:
    conflicts = []
    for row in conn.execute(
        "SELECT alias_name, COUNT(DISTINCT team_id) AS c, GROUP_CONCAT(DISTINCT team_id) AS team_ids "
        "FROM team_aliases GROUP BY alias_name HAVING COUNT(DISTINCT team_id) > 1"
    ):
        conflicts.append({"alias_name": row["alias_name"], "team_ids": row["team_ids"]})
    return {"alias_points_to_multiple_teams": _issue(conflicts)}


def check_cutoff_boundary(rows: List[Dict[str, Any]], cutoff_dt: datetime,
                          kickoff_dt: Optional[datetime]) -> Dict[str, Any]:
    """Doklad o hranici: žádný zdrojový zápas nesmí být po cutoffu ani po výkopu."""
    after_cutoff = []
    at_or_after_kickoff = []
    unparseable = []
    for row in rows:
        dt = _parse_dt(row.get("scheduled_at"))
        if dt is None:
            unparseable.append({"match_id": row.get("match_id"), "scheduled_at": row.get("scheduled_at")})
            continue
        if dt > cutoff_dt:
            after_cutoff.append({"match_id": row.get("match_id"), "scheduled_at": row.get("scheduled_at")})
        if kickoff_dt is not None and dt >= kickoff_dt:
            at_or_after_kickoff.append({"match_id": row.get("match_id"), "scheduled_at": row.get("scheduled_at")})
    return {
        "rows_checked": len(rows),
        "after_cutoff": _issue(after_cutoff),
        "at_or_after_kickoff": _issue(at_or_after_kickoff),
        "unparseable": _issue(unparseable),
        "clean": not after_cutoff and not at_or_after_kickoff and not unparseable,
    }


def audit_prediction_cutoff(db_path: str, target_match_id: int, cutoff_datetime: str) -> Dict[str, Any]:
    conn = _connect_ro(db_path)
    try:
        target = conn.execute(
            "SELECT id, home_team_id, away_team_id, competition_id, competition, scheduled_at "
            "FROM matches WHERE id = ?", (target_match_id,)
        ).fetchone()
    finally:
        conn.close()
    if not target:
        return {"target_match_id": target_match_id, "found": False}
    cutoff_dt = _parse_dt(cutoff_datetime)
    if cutoff_dt is None:
        raise ValueError(f"Unparseable cutoff_datetime: {cutoff_datetime!r}")
    kickoff_dt = _parse_dt(target["scheduled_at"])
    repo = StatisticsRepository(db_path=db_path)
    sources: Dict[str, List[Dict[str, Any]]] = {}
    for team_id in (target["home_team_id"], target["away_team_id"]):
        if team_id is not None:
            sources[f"recent_matches_team_{team_id}"] = repo.get_team_recent_matches(
                team_id, cutoff_datetime, before_kickoff=target["scheduled_at"])
    if target["home_team_id"] is not None and target["away_team_id"] is not None:
        sources["head_to_head"] = repo.get_head_to_head(
            target["home_team_id"], target["away_team_id"], cutoff_datetime,
            before_kickoff=target["scheduled_at"])
    sources["league_matches"] = repo.get_league_matches(target_match_id, cutoff_datetime)

    sections = {name: check_cutoff_boundary(rows, cutoff_dt, kickoff_dt) for name, rows in sources.items()}
    return {
        "target_match_id": target_match_id,
        "found": True,
        "cutoff_datetime": cutoff_datetime,
        "kickoff": target["scheduled_at"],
        "sources": sections,
        "clean": all(s["clean"] for s in sections.values()),
    }


def audit_history(db_path: str, target_match_id: Optional[int] = None,
                  cutoff_datetime: Optional[str] = None) -> Dict[str, Any]:
    conn = _connect_ro(db_path)
    try:
        totals = {
            "matches": conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0],
            "history_rows": conn.execute(
                "SELECT COUNT(*) FROM match_statistics WHERE home_goals IS NOT NULL AND away_goals IS NOT NULL"
            ).fetchone()[0],
            "teams": conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0],
            "aliases": conn.execute("SELECT COUNT(*) FROM team_aliases").fetchone()[0],
        }
        report = {
            "audit": "history_readonly",
            "db_path": db_path,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "totals": totals,
            "issues": {},
            "clean": True,
        }
        for name, fn in (
            ("duplicates", _check_duplicates),
            ("team_references", _check_team_references),
            ("scores", _check_scores),
            ("competitions", _check_competitions),
            ("timezones", _check_timezones),
            ("aliases", _check_aliases),
        ):
            section = fn(conn)
            report["issues"][name] = section
            report["clean"] = report["clean"] and all(part["count"] == 0 for part in section.values())
    finally:
        conn.close()

    if target_match_id is not None:
        if not cutoff_datetime:
            raise ValueError("cutoff_datetime is required with target_match_id")
        report["cutoff_audit"] = audit_prediction_cutoff(db_path, target_match_id, cutoff_datetime)
        report["clean"] = report["clean"] and report["cutoff_audit"].get("clean", False)
    return report


def save_report(report: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only audit historie zapasu (TODO bod 9)")
    parser.add_argument("db_path", nargs="?", default="database/football.db")
    parser.add_argument("--match-id", type=int, default=None)
    parser.add_argument("--cutoff", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    report = audit_history(args.db_path, target_match_id=args.match_id, cutoff_datetime=args.cutoff)
    print(json.dumps({
        "db_path": report["db_path"],
        "clean": report["clean"],
        "totals": report["totals"],
        "issue_counts": {
            section: {k: v["count"] for k, v in parts.items()}
            for section, parts in report["issues"].items()
        },
        "cutoff_clean": report.get("cutoff_audit", {}).get("clean"),
    }, ensure_ascii=False, indent=2))
    if args.output:
        save_report(report, args.output)
        print(f"Full report saved to {args.output}")
    return 0 if report["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
