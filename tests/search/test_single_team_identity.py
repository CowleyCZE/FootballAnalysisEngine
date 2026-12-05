"""Běh M589: dotaz na profil týmu (bez home/away) nesmí vracet výsledky bez zmínky o týmu."""
import asyncio

from app.search.engine import SearchEngine
from app.search.models import QuerySpec


class _FakeClient:
    def __init__(self, results):
        self.results = results

    async def search(self, query, language="all", time_range=None):
        return {"results": self.results, "unresponsive_engines": [], "engines": []}


def _run(results, team):
    engine = SearchEngine(client=_FakeClient(results))
    return asyncio.run(engine.search(QuerySpec(query="q"), team=team))


def test_single_team_query_drops_results_without_team_mention():
    results = [
        {"url": "https://sparta.cz/cs/zapas/1", "title": "Sparta Praha – Slovácko", "content": "football match preview league"},
        {"url": "https://example.org/random", "title": "Random football league news", "content": "football match standings league"},
    ]
    urls = [r.url for r in _run(results, "Sparta Praha")]
    assert "https://example.org/random" not in urls


def test_mentions_team_uses_significant_name_parts():
    from app.search.models import SearchResult

    r = SearchResult(title="Sparta v Plzni", url="https://x.cz/a", content="")
    assert SearchEngine._mentions_team(r, "Sparta Praha")
    assert not SearchEngine._mentions_team(SearchResult(title="Praha weather", url="https://x.cz/b", content=""), "Sparta Praha")


def test_profile_query_accepts_accented_alias_with_single_team_threshold():
    # Profile jobs use `team=...`; alias/accent matching must work in both the
    # confidence gate and the final mention guard.
    results = [{
        "url": "https://fkmb.cz/novinky/forma",
        "title": "Mladá Boleslav: aktuální forma týmu",
        "content": "Klub zveřejnil přehled výsledků A týmu.",
    }]
    found = _run(results, "FK Mlada Boleslav")
    assert len(found) == 1
    assert found[0].relevance > 0


def test_profile_query_still_rejects_unrelated_city_only_result():
    results = [{
        "url": "https://example.org/praha",
        "title": "Praha dnes",
        "content": "Zprávy z města.",
    }]
    assert _run(results, "Sparta Praha") == []
