# -*- coding: utf-8 -*-
"""Fallback druh\u00e1 \u0161ance p\u0159i EMPTY_SEARCH (b\u011bh 18. kola Chance Ligy 7. 12. 2026).

SearXNG (bing+wikipedia) vracel pro \u010desk\u00e9 t\u00fdmy 0 raw v\u00fdsledk\u016f i po 3 pokusech jobu
a \u00falohy kon\u010dily FAILED/NO_RESULT, a\u010dkoliv jednoduch\u00fd dotaz "{t\u00fdm} fotbal" v\u00fdsledky
m\u00e1. ResearchEngine proto p\u0159ed uzav\u0159en\u00edm NO_RESULT zkus\u00ed jednoduch\u00e9 fallback dotazy.
"""
import sqlite3
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.research.engine import ResearchEngine
from app.research.models import ResearchStatus
from app.research.query_builder import QueryBuilder


CUTOFF = datetime(2026, 12, 7, 12, 0, 0)
GOOD_RESULT = {
    "title": "Mlada Boleslav Team News",
    "url": "https://www.bbc.com/sport/football/12345",
    "content": "Bukayo Saka is ruled out of Saturday match due to injury.",
    "published_at": "2026-12-06T10:00:00Z",
}
GOOD_RESULT_2 = {
    "title": "Mlada Boleslav Official Team News",
    "url": "https://www.arsenal.com/news/injury-update",
    "content": "Bukayo Saka is unavailable for selection.",
    "published_at": "2026-12-06T11:00:00Z",
}
GOOD_CRAWL = {
    "status": "success",
    "url": "https://www.bbc.com/sport/football/12345",
    "title": "Mlada Boleslav Team News",
    "text": "Mlada Boleslav confirmed that Bukayo Saka is ruled out of Saturday match due to injury. The winger will be unavailable for selection.",
    "published_at": "2026-12-06T10:00:00Z",
}


@pytest.fixture
def task_db(tmp_path):
    db_file = str(tmp_path / "fallback.db")
    from app.database.research_repository import ResearchRepository

    repo = ResearchRepository(db_path=db_file)
    with sqlite3.connect(db_file) as conn:
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (301, 'RUN-301', 'RUNNING', '2026-12-07T10:00:00')")
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1, 'Mlada Boleslav', 'mlada boleslav'), (2, 'Pardubice', 'pardubice')")
        conn.execute("INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at) VALUES (70, 'Chance Liga', 1, 2, '2026-12-12T15:00:00')")
        conn.execute(
            """INSERT INTO research_tasks(
                id, run_id, run_db_id, match_id, task_uuid, domain, task_type, description,
                required, priority, capabilities_json, data_cutoff_at, home_team, away_team,
                competition, scheduled_at, status
            ) VALUES (3, 'RUN-301', 301, 70, 'TASK-70-ABSENCES_HOME-C1', 'ABSENCES_HOME',
                      'NEWS_COLLECTION', 'Absence Mlada Boleslav', 1, 90, '[]',
                      '2026-12-07T12:00:00', 'Mlada Boleslav', 'Pardubice', 'Chance Liga',
                      '2026-12-12T15:00:00', 'RUNNING')"""
        )
    return repo


def _task():
    from app.research.models import ResearchTask

    return ResearchTask(
        task_id=3, run_id=301, match_id=70, domain="ABSENCES_HOME",
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team="Mlada Boleslav", away_team="Pardubice",
        competition="Chance Liga", scheduled_at=datetime(2026, 12, 12, 15, 0, 0),
    )


class _EmptyUnlessFallbackClient:
    """Pl\u00e1novan\u00e9 \u0161ablony vracej\u00ed 0 v\u00fdsledk\u016f, fallback dotazy nic najdou."""

    def __init__(self):
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        if "fotbal" in query or "football" in query:
            return [dict(GOOD_RESULT), dict(GOOD_RESULT_2)]
        return []


class _OnePlannedErrorRestEmptyClient:
    """Jeden plánovaný dotaz selže výjimkou, ostatní vrátí 0 výsledků;
    fallback musí přesto proběhnout (běh 20261208_000746)."""

    def __init__(self):
        self.calls = 0
        self.search_args = []

    def search(self, query):
        self.calls += 1
        self.search_args.append(query)
        if "fotbal" in query or "football" in query:
            return [dict(GOOD_RESULT), dict(GOOD_RESULT_2)]
        if self.calls == 1:
            raise RuntimeError("transient outage")
        return []


class _FallbackErrorsClient:
    """Pl\u00e1novan\u00e9 \u0161ablony vracej\u00ed 0 v\u00fdsledk\u016f, fallback dotazy sel\u017eou v\u00fdjimkou."""

    def search(self, query):
        if "fotbal" in query or "football" in query:
            raise RuntimeError("SearXNG outage")
        return []


class _AlwaysEmptyClient:
    def search(self, query):
        return []


def test_fallback_queries_are_simple_and_deduplicated():
    qb = QueryBuilder()
    queries = qb.build_fallback_queries(_task())
    assert [q["query"] for q in queries] == [
        "Mladá Boleslav fotbal", "Mladá Boleslav football",
        "Pardubice fotbal", "Pardubice football",
    ]
    assert all(q["type"] == "FALLBACK" for q in queries)


def test_fallback_rescues_empty_search(task_db):
    client = _EmptyUnlessFallbackClient()
    crawler = MagicMock()
    crawler.crawl.return_value = dict(GOOD_CRAWL)
    engine = ResearchEngine(search_client=client, crawler=crawler, repository=task_db)
    result = engine.execute(_task())
    assert any(" fotbal" in q or " football" in q for q in client.queries)
    assert result.status == ResearchStatus.SUCCESS
    assert result.claims


def test_fallback_saves_queries_to_research_queries(task_db):
    client = _EmptyUnlessFallbackClient()
    crawler = MagicMock()
    crawler.crawl.return_value = dict(GOOD_CRAWL)
    engine = ResearchEngine(search_client=client, crawler=crawler, repository=task_db)
    engine.execute(_task())
    with sqlite3.connect(str(task_db.db_path) if hasattr(task_db, "db_path") else task_db.db_path) as conn:
        rows = conn.execute("SELECT query, query_type FROM research_queries WHERE query_type = 'FALLBACK'").fetchall()
    assert rows, "fallback dotazy se musí zapisovat do research_queries"
    assert any("fotbal" in q for q, _ in rows)


def test_fallback_runs_despite_planned_query_error(task_db):
    client = _OnePlannedErrorRestEmptyClient()
    crawler = MagicMock()
    crawler.crawl.return_value = dict(GOOD_CRAWL)
    engine = ResearchEngine(search_client=client, crawler=crawler, repository=task_db)
    result = engine.execute(_task())
    assert any(" fotbal" in q or " football" in q for q in (client.search_args or [])) or client.calls > 1
    assert result.status == ResearchStatus.SUCCESS


def test_fallback_errors_lead_to_failed_engine_outage(task_db):
    engine = ResearchEngine(search_client=_FallbackErrorsClient(), crawler=MagicMock(), repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.FAILED
    assert result.reason_code == "ENGINE_OUTAGE"
    assert result.retriable is True


def test_all_empty_still_no_result(task_db):
    engine = ResearchEngine(search_client=_AlwaysEmptyClient(), crawler=MagicMock(), repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == "EMPTY_SEARCH"
    assert result.retriable is True
