# -*- coding: utf-8 -*-
"""Offline testy Query Labu (scripts/query_lab.py): renderovani dotazu, jazyk, souhrn odpovedi.

Query Lab umoznuje ladit sablony z config/research_queries.yaml bez cekani na nove kolo
(behy 117-124: 72x EMPTY_SEARCH, 36x FILTERED_OUT, viz opravy-todo.md).
"""
import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_module():
    spec = importlib.util.spec_from_file_location("query_lab_test", str(ROOT / "scripts" / "query_lab.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_plan_queries_renders_templates_and_canonical_names():
    mod = _load_module()
    cutoff = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    planned = mod.plan_queries(["Sigma Olomouc", "FK Teplice"], "Chance Liga", ["ABSENCES_HOME"], cutoff)
    assert planned, "plan nesmi byt prazdny"
    for item in planned:
        assert item["domain"] == "ABSENCES_HOME"
        assert item["type"] and item["query"]
        assert "Sigma Olomouc" in item["query"]
        # kanonicke nazvy: zkratky/aliasy z team_aliases se nesmi objevit
        assert "sigma" not in item["query"].lower().replace("sigma olomouc", "")


def test_plan_queries_requires_teams():
    mod = _load_module()
    try:
        mod.plan_queries([], "Chance Liga", ["ABSENCES_HOME"], datetime.now(timezone.utc))
    except SystemExit:
        return
    raise AssertionError("bez timu ma byt SystemExit")


def test_search_language_cs_for_czech_competition(monkeypatch):
    monkeypatch.delenv("FAE_SEARCH_LANGUAGE", raising=False)
    mod = _load_module()
    lang_task = mod.ResearchTask(
        task_id=0, run_id=0, match_id=0, domain="ABSENCES_HOME", task_type="NEWS_COLLECTION",
        description="query lab", required=False, priority=50,
        data_cutoff_at=datetime.now(timezone.utc), home_team="Sigma Olomouc", away_team="FK Teplice",
        competition="Chance Liga", scheduled_at=datetime.now(timezone.utc),
    )
    assert mod.ResearchEngine._search_language(lang_task) == "cs-CZ"


def test_summarize_payload_counts_domains_and_titles():
    mod = _load_module()
    payload = {
        "results": [
            {"url": "https://www.fkteplice.cz/clanek", "title": "FK Teplice: rozcestnik kola"},
            {"url": "https://cs.wikipedia.org/wiki/FK_Teplice", "title": "FK Teplice \u2013 Wikipedie"},
            {"url": "https://fkteplice.cz/jiny", "title": "Teplice jiny clanek"},
        ],
        "unresponsive_engines": [],
    }
    summary = mod.summarize_payload(payload)
    assert summary["count"] == 3
    assert summary["top_domains"]["fkteplice.cz"] == 2
    assert summary["top_domains"]["cs.wikipedia.org"] == 1
    assert len(summary["titles"]) == 3


def test_summarize_payload_handles_garbage():
    mod = _load_module()
    summary = mod.summarize_payload(None)
    assert summary == {"count": 0, "top_domains": {}, "titles": [], "identity_pass": 0, "top_results": [], "unresponsive_engines": []}
    summary = mod.summarize_payload({"results": [{"url": "not a url", "title": ""}], "unresponsive_engines": ["bing"]})
    assert summary["count"] == 1
    assert summary["top_domains"] == {}
    assert summary["unresponsive_engines"] == ["bing"]


def test_summarize_payload_identity_pass_filters_brand_noise():
    mod = _load_module()
    payload = {
        "results": [
            {"url": "https://sigmafotbal.cz/clanek", "title": "SK Sigma Olomouc \u2013 zpr\u00e1vy a tabulka",
             "content": "Fotbalov\u00e9 zpr\u00e1vy z Chance Ligy: sestava, brank\u00e1\u0159, v\u00fdsledky."},
            {"url": "https://www.sigma-global.com/lenses", "title": "Sigma lenses", "content": "Camera optics and lenses."},
            {"url": "https://en.wikipedia.org/wiki/Sigma", "title": "Sigma", "content": "Greek letter."},
        ],
        "unresponsive_engines": [],
    }
    summary = mod.summarize_payload(payload, home_team="Sigma Olomouc", competition="Chance Liga")
    # Lens/generic pages must not pass single-team identity threshold, club page must.
    assert summary["identity_pass"] == 1
    assert summary["top_results"][0]["domain"] == "sigmafotbal.cz"
    assert summary["top_results"][0]["conf"] >= mod._IDENTITY_PASS_THRESHOLD


def test_raw_queries_parses_semicolon_list():
    mod = _load_module()
    assert mod.raw_queries("") == []
    parsed = mod.raw_queries("Sigma Olomouc soupiska ; SK Sigma Olomouc Chance Liga ;  ")
    assert [p["query"] for p in parsed] == ["Sigma Olomouc soupiska", "SK Sigma Olomouc Chance Liga"]
    assert all(p["type"] == "RAW" and p["domain"] == "RAW" for p in parsed)
