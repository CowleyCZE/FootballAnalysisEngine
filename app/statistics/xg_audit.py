"""Audit p\u016fvodu a pokryt\u00ed xG dat (TODO 10). Read-only report nad DB: definice, zdroje, duplicity, pokryt\u00ed a cutoff.

Odpov\u00edd\u00e1 na: kolik xG z\u00e1pas\u016f m\u00e1me na t\u00fdm/sez\u00f3nu/stranu, z jak\u00e9ho zdroje a s jakou definic\u00ed,
kde chyb\u00ed (z\u016fst\u00e1vaj\u00ed chyb\u011bj\u00edc\u00ed, nikdy se nedopl\u0148uj\u00ed nulou), kde se m\u00edchaj\u00ed r\u016fzn\u00e9 definice
a kde jsou duplicitn\u00ed pozorov\u00e1n\u00ed.

Pou\u017eit\u00ed:
    python -m app.statistics.xg_audit --db database/football.db [--cutoff 2026-01-01] [--competition "Chance Liga"]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_PROBLEMS = 25


def _ratio(numerator: int, denominator: int) -> Optional[float]:
    return round(numerator / denominator, 4) if denominator else None


def _period_bucket(rows: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    times = sorted(str(r[key]) for r in rows)
    return {"n": len(rows), "from": times[0] if times else None, "to": times[-1] if times else None}


def xg_audit(db_path: str, cutoff: Optional[str] = None,
             competition: Optional[str] = None) -> Dict[str, Any]:
    """Spo\u010d\u00edt\u00e1 audit xG pokryt\u00ed, definic, zdroj\u016f a duplicit (jen \u010dten\u00ed, respektuje cutoff)."""
    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cutoff": cutoff, "competition": competition,
        "definitions": {}, "mixed_definition_seasons": {},
        "coverage": {"overall": {}, "by_season": {}, "by_team": {}},
        "advanced_metrics": {},
        "observations": {"n": 0, "sources": {}, "seasons": {}, "duplicate_fixtures": [],
                         "overlap_with_statistics": 0},
        "suspicious_zero_xg": [], "problems": [],
    }
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        return {"error": f"DB nelze otev\u0159\u00edt ({type(exc).__name__})."}

    try:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = [t for t in ("matches", "match_statistics", "teams") if t not in tables]
        if missing:
            conn.close()
            report["error"] = f"DB nem\u00e1 pot\u0159ebn\u00e9 tabulky: {', '.join(missing)}."
            return report
        team_names = {int(r["id"]): r["name"] for r in conn.execute("SELECT id, name FROM teams")}

        sql = (
            "SELECT m.id, m.competition, m.season, m.scheduled_at, m.home_team_id, m.away_team_id, "
            "ms.home_xg, ms.away_xg, ms.home_xga, ms.away_xga, "
            "ms.home_npxg, ms.away_npxg, ms.home_gs_adj_xg, ms.away_gs_adj_xg, "
            "ms.xg_metric_definition "
            "FROM matches m JOIN match_statistics ms ON ms.match_id = m.id "
            "WHERE ms.home_goals IS NOT NULL AND ms.away_goals IS NOT NULL"
        )
        params: List[Any] = []
        if competition:
            sql += " AND (m.competition = ? OR m.competition_id IN (SELECT id FROM competitions WHERE name = ?))"
            params += [competition, competition]
        if cutoff:
            sql += " AND date(m.scheduled_at) <= date(?)"
            params.append(cutoff)
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        stat_keys = {
            (str(r["scheduled_at"])[:10], int(r["home_team_id"]), int(r["away_team_id"])) for r in rows
        }

        per_season: Dict[str, Dict[str, int]] = {}
        per_team: Dict[int, Dict[str, Dict[str, int]]] = {}
        definitions: Dict[str, int] = {}
        defs_by_season: Dict[str, Dict[str, int]] = {}
        npxg_present = gs_adj_present = xga_present = 0
        zero_xg_rows: List[Dict[str, Any]] = []

        for row in rows:
            season = str(row["season"] or "nezn\u00e1m\u00e1")
            home_id, away_id = int(row["home_team_id"]), int(row["away_team_id"])
            season_stats = per_season.setdefault(season, {
                "played": 0, "with_xg": 0, "home_with_xg": 0, "away_with_xg": 0})
            season_stats["played"] += 1
            for side, team_id, col in (("home", home_id, "home_xg"), ("away", away_id, "away_xg")):
                team_stats = per_team.setdefault(team_id, {
                    "home": {"played": 0, "with_xg": 0}, "away": {"played": 0, "with_xg": 0}})
                team_stats[side]["played"] += 1
                if row[col] is not None:
                    team_stats[side]["with_xg"] += 1
                    season_stats[f"{side}_with_xg"] += 1
            has_xg = row["home_xg"] is not None or row["away_xg"] is not None
            if has_xg:
                season_stats["with_xg"] += 1
                definition = str(row["xg_metric_definition"] or "nezad\u00e1na")
                definitions[definition] = definitions.get(definition, 0) + 1
                defs_by_season.setdefault(season, {})
                defs_by_season[season][definition] = defs_by_season[season].get(definition, 0) + 1
                if row["home_npxg"] is not None or row["away_npxg"] is not None:
                    npxg_present += 1
                if row["home_gs_adj_xg"] is not None or row["away_gs_adj_xg"] is not None:
                    gs_adj_present += 1
                if row["home_xga"] is not None or row["away_xga"] is not None:
                    xga_present += 1
                if row["home_xg"] == 0 or row["away_xg"] == 0:
                    zero_xg_rows.append(row)

        n_played = len(rows)
        n_with_xg = sum(s["with_xg"] for s in per_season.values())
        report["coverage"]["overall"] = {
            "played": n_played, "with_xg": n_with_xg,
            "coverage": _ratio(n_with_xg, n_played),
            "period": _period_bucket(rows, "scheduled_at"),
        }
        report["coverage"]["by_season"] = {
            season: {
                "played": s["played"], "with_xg": s["with_xg"],
                "coverage": _ratio(s["with_xg"], s["played"]),
                "home_side_coverage": _ratio(s["home_with_xg"], s["played"]),
                "away_side_coverage": _ratio(s["away_with_xg"], s["played"]),
            }
            for season, s in sorted(per_season.items())
        }
        report["coverage"]["by_team"] = {
            team_names.get(team_id, f"team {team_id}"): {
                "home": {
                    "played": sides["home"]["played"], "with_xg": sides["home"]["with_xg"],
                    "coverage": _ratio(sides["home"]["with_xg"], sides["home"]["played"]),
                },
                "away": {
                    "played": sides["away"]["played"], "with_xg": sides["away"]["with_xg"],
                    "coverage": _ratio(sides["away"]["with_xg"], sides["away"]["played"]),
                },
            }
            for team_id, sides in sorted(per_team.items())
        }
        report["definitions"] = dict(sorted(definitions.items(), key=lambda kv: -kv[1]))
        report["mixed_definition_seasons"] = {
            season: defs for season, defs in sorted(defs_by_season.items()) if len(defs) > 1
        }
        report["advanced_metrics"] = {
            "matches_with_xg": n_with_xg,
            "npxg": {"present": npxg_present, "missing": n_with_xg - npxg_present,
                     "coverage": _ratio(npxg_present, n_with_xg)},
            "gs_adj_xg": {"present": gs_adj_present, "missing": n_with_xg - gs_adj_present,
                          "coverage": _ratio(gs_adj_present, n_with_xg)},
            "xga": {"present": xga_present, "missing": n_with_xg - xga_present,
                    "coverage": _ratio(xga_present, n_with_xg)},
        }
        report["suspicious_zero_xg"] = [
            {"match_id": int(r["id"]), "scheduled_at": r["scheduled_at"]} for r in zero_xg_rows
        ]

        if "match_xg_observations" in tables:
            obs_sql = (
                "SELECT match_date, competition, season, home_team_id, away_team_id, "
                "home_xg, away_xg, source_file FROM match_xg_observations WHERE 1=1"
            )
            obs_params: List[Any] = []
            if competition:
                obs_sql += " AND competition = ?"
                obs_params.append(competition)
            if cutoff:
                obs_sql += " AND date(match_date) <= date(?)"
                obs_params.append(cutoff)
            obs = [dict(r) for r in conn.execute(obs_sql, obs_params).fetchall()]
            sources: Dict[str, int] = {}
            obs_seasons: Dict[str, int] = {}
            fixture_sources: Dict[tuple, set] = {}
            for r in obs:
                source = str(r["source_file"] or "nezad\u00e1n")
                sources[source] = sources.get(source, 0) + 1
                obs_seasons[str(r["season"] or "nezn\u00e1m\u00e1")] = \
                    obs_seasons.get(str(r["season"] or "nezn\u00e1m\u00e1"), 0) + 1
                key = (str(r["match_date"]), int(r["home_team_id"]), int(r["away_team_id"]))
                fixture_sources.setdefault(key, set()).add(source)
            report["observations"] = {
                "n": len(obs),
                "sources": dict(sorted(sources.items(), key=lambda kv: -kv[1])),
                "seasons": dict(sorted(obs_seasons.items())),
                "duplicate_fixtures": [
                    {"match_date": k[0], "home_team_id": k[1], "away_team_id": k[2],
                     "sources": sorted(v)}
                    for k, v in sorted(fixture_sources.items()) if len(v) > 1
                ],
                "overlap_with_statistics": sum(1 for k in fixture_sources if k in stat_keys),
            }
        conn.close()
    except sqlite3.Error as exc:
        report["error"] = f"Dotaz nad DB selhal ({type(exc).__name__}: {exc})."
        return report

    problems: List[str] = []
    for season, defs in report["mixed_definition_seasons"].items():
        problems.append(f"Sezona {season}: v\u00edce definic xG ({', '.join(sorted(defs))}) \u2013 "
                        "bez normalizace nejsou v\u00e1hy mezi definicemi srovnateln\u00e9.")
    if report["suspicious_zero_xg"]:
        problems.append(f"{len(report['suspicious_zero_xg'])} z\u00e1pas\u016f m\u00e1 xG p\u0159esn\u011b 0 \u2013 "
                        "zkontroluj, zda jde o skute\u010dnou hodnotu, nikoli chyb\u011bj\u00edc\u00ed data zapsan\u00e1 jako nula.")
    if report["observations"]["duplicate_fixtures"]:
        problems.append(f"{len(report['observations']['duplicate_fixtures'])} fixture m\u00e1 xG pozorov\u00e1n\u00ed "
                        "z v\u00edce zdroj\u016f \u2013 v\u00e1\u017e je jen po normalizaci definic.")
    if report["observations"]["overlap_with_statistics"]:
        problems.append(f"{report['observations']['overlap_with_statistics']} pozorov\u00e1n\u00ed se duplikuje "
                        "s xG v match_statistics \u2013 do v\u00e1\u017een\u00fdch pr\u016fm\u011br\u016f zahrnuj jen jeden z\u00e1znam na z\u00e1pas.")
    if report["advanced_metrics"].get("matches_with_xg") and any(
            metric.get("missing") for metric in report["advanced_metrics"].values() if isinstance(metric, dict)):
        problems.append("Pokro\u010dil\u00e9 metriky (npxg, gs_adj_xg, xga) nejsou \u00fapln\u00e9 \u2013 chyb\u011bj\u00edc\u00ed hodnoty "
                        "z\u016fst\u00e1vaj\u00ed chyb\u011bj\u00edc\u00ed (nenahrazuj je nulou ani pr\u016fm\u011brem).")
    report["problems"] = problems[:MAX_PROBLEMS]
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit p\u016fvodu a pokryt\u00ed xG dat (read-only)")
    parser.add_argument("--db", default="database/football.db")
    parser.add_argument("--cutoff", default=None, help="Zahrne jen z\u00e1pasy do tohoto data (YYYY-MM-DD)")
    parser.add_argument("--competition", default=None, help="N\u00e1zev sout\u011b\u017ee (v\u00fdchoz\u00ed: v\u0161echny)")
    parser.add_argument("--report", default="docs/xg_audit_report.json")
    args = parser.parse_args(argv)

    report = xg_audit(args.db, cutoff=args.cutoff, competition=args.competition)
    if "error" in report:
        print(f"Audit xG selhal: {report['error']}")
        return 2
    overall = report["coverage"]["overall"]
    print(f"Audit xG: {overall['with_xg']}/{overall['played']} odehran\u00fdch z\u00e1pas\u016f s xG "
          f"(pokryt\u00ed {overall['coverage']})")
    for season, stats in report["coverage"]["by_season"].items():
        print(f"  {season}: {stats['with_xg']}/{stats['played']} (dom\u00e1c\u00ed {stats['home_side_coverage']}, "
              f"venkovn\u00ed {stats['away_side_coverage']})")
    if report["definitions"]:
        print(f"  Definice: {report['definitions']}")
    for problem in report["problems"]:
        print(f"  ! {problem}")
    if args.report:
        os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
        print(f"  Report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
