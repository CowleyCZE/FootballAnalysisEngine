#!/usr/bin/env python3
"""Query Lab: renderovani a (volitelně) živé otestování výzkumných dotazů proti SearXNG.

Ladění šablon v config/research_queries.yaml bez čekání na nové kolo (běhy 117–124:
72× EMPTY_SEARCH, 36× FILTERED_OUT, viz opravy-todo.md bod Research / Kvalita výsledků):
- bez `--execute` jen vypíše naplánované dotazy (offline, deterministické, bez sítě),
- s `--execute` je pošle na lokální SearXNG (read-only vyhledávání, standardní limiter)
  a reportuje počet výsledků + top domény pro každou šablonu.

Příklady:
  python scripts/query_lab.py --teams "Sigma Olomouc,FK Teplice" --competition "Chance Liga"
  python scripts/query_lab.py --teams "Sigma Olomouc,FK Teplice" --competition "Chance Liga" \
      --domains ABSENCES_HOME,TEAM_PROFILE_HOME --execute --json /tmp/query_lab.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.research.engine import ResearchEngine
from app.research.models import ResearchTask
from app.research.query_builder import QueryBuilder
from app.search.searxng_client import SearXNGClient


def _parse_teams(raw: str) -> List[str]:
    return [t.strip() for t in (raw or "").split(",") if t.strip()]


def plan_queries(teams: List[str], competition: str, domains: List[str], cutoff: datetime) -> List[Dict[str, Any]]:
    """Renderuje všechny šablony z config/research_queries.yaml pro zadané týmy a domény."""
    if not teams:
        raise SystemExit("Zadejte alespoň jeden tým: --teams \"T\u00fdm A,T\u00fdm B\"")
    home = teams[0]
    away = teams[1] if len(teams) > 1 else ""
    qb = QueryBuilder()
    planned: List[Dict[str, Any]] = []
    for domain in domains:
        task = ResearchTask(
            task_id=0, run_id=0, match_id=0, domain=domain, task_type="NEWS_COLLECTION",
            description="query lab", required=False, priority=50,
            data_cutoff_at=cutoff, home_team=home, away_team=away,
            competition=competition, scheduled_at=cutoff,
        )
        for q in qb.build_queries(task):
            planned.append({"domain": domain, "query": q["query"], "type": q["type"]})
    return planned


def summarize_payload(payload: Any) -> Dict[str, Any]:
    """Souhrn odpovědi SearXNG: počet výsledků, top domény, první titulky."""
    results = payload.get("results", []) if isinstance(payload, dict) else []
    domains: Counter = Counter()
    titles: List[str] = []
    for item in results:
        try:
            host = urlparse(str(item.get("url") or "")).netloc.lower()
        except Exception:
            host = ""
        if host.startswith("www."):
            host = host[4:]
        if host:
            domains[host] += 1
        if len(titles) < 3:
            titles.append(str(item.get("title") or "")[:80])
    unresponsive = payload.get("unresponsive_engines", []) if isinstance(payload, dict) else []
    return {
        "count": len(results),
        "top_domains": dict(domains.most_common(5)),
        "titles": titles,
        "unresponsive_engines": [str(e) for e in (unresponsive or [])][:4],
    }


async def _execute(planned: List[Dict[str, Any]], language: str) -> List[Dict[str, Any]]:
    client = SearXNGClient()
    out: List[Dict[str, Any]] = []
    for item in planned:
        try:
            payload = await client.search(item["query"], language=language)
            summary = summarize_payload(payload)
            summary["error"] = None
        except Exception as exc:
            summary = {"count": 0, "top_domains": {}, "titles": [], "unresponsive_engines": [],
                       "error": f"{type(exc).__name__}: {exc}"[:160]}
        out.append({**item, **summary})
        print(f"[{item['domain']}/{item['type']}] count={summary['count']} err={summary['error'] or '-'} :: {item['query']}")
        if summary["top_domains"]:
            print("    top: " + ", ".join(f"{d}({n})" for d, n in summary["top_domains"].items()))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Query Lab pro výzkumné dotazy (read-only).")
    parser.add_argument("--teams", required=True, help="Týmy oddělené čárkou (domácí,hostující)")
    parser.add_argument("--competition", default="Chance Liga")
    parser.add_argument("--domains", default="", help="Domény oddělené čárkou; prázdné = všechny z research_queries.yaml")
    parser.add_argument("--cutoff", default="", help="ISO data_cutoff_at; výchozí = teď")
    parser.add_argument("--execute", action="store_true", help="Živě volat SearXNG (jinak jen výpis dotazů)")
    parser.add_argument("--json", dest="json_out", default="", help="Cesta pro JSON výstup")
    args = parser.parse_args()

    teams = _parse_teams(args.teams)
    cutoff = datetime.fromisoformat(args.cutoff) if args.cutoff else datetime.now()
    config = QueryBuilder().config
    domains = [d.strip() for d in args.domains.split(",") if d.strip()] or [
        key for key, value in config.items() if isinstance(value, dict) and key != "DEFAULT"
    ]
    planned = plan_queries(teams, args.competition, domains, cutoff)

    lang_task = ResearchTask(
        task_id=0, run_id=0, match_id=0, domain=domains[0] if domains else "", task_type="NEWS_COLLECTION",
        description="query lab", required=False, priority=50, data_cutoff_at=cutoff,
        home_team=teams[0], away_team=teams[1] if len(teams) > 1 else "",
        competition=args.competition, scheduled_at=cutoff,
    )
    language = ResearchEngine._search_language(lang_task)
    print(f"Týmy: {teams} | soutěž: {args.competition} | jazyk dotazu: {language} | domény: {len(domains)} | dotazů: {len(planned)}")
    for item in planned:
        print(f"  [{item['domain']}/{item['type']}] {item['query']}")

    if args.execute:
        print("\nŽivé testování SearXNG (read-only)...")
        results = asyncio.run(_execute(planned, language))
        empty = sum(1 for r in results if r["count"] == 0)
        print(f"\nSouhrn: {len(results)} dotazů, {empty} prázdných, {len(results) - empty} s výsledky.")
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as fh:
                json.dump({"teams": teams, "competition": args.competition, "language": language, "results": results}, fh, ensure_ascii=False, indent=2)
            print(f"JSON uložen: {args.json_out}")


if __name__ == "__main__":
    main()
