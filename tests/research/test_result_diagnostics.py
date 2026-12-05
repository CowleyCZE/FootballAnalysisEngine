"""TODO bod 2 – strukturovaná diagnostika průchodu výsledků research."""
import sqlite3
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.research.engine import ResearchEngine
from app.research.models import ResearchStatus
from app.research.research_result import ResearchMetrics, ResearchResult
from app.search.models import SearchDiagnostics


CUTOFF = datetime(2026, 10, 3, 12, 0, 0)


def _diag(raw=5, unique=4, sport=4, cutoff=3, final=2, samples=None):
    return SearchDiagnostics(
        query="q",
        raw_count=raw,
        normalized_count=raw,
        dedup_count=unique,
        sport_filtered_count=sport,
        cutoff_filtered_count=cutoff,
        identity_filtered_count=final,
        relevance_filtered_count=final,
        final_count=final,
        identity_dropped_samples=samples or [],
    )


def test_aggregate_sums_counts_and_keeps_reasons():
    diags = [
        _diag(raw=5, unique=4, sport=4, cutoff=3, final=2, samples=["A <a>", "B <b>"]),
        _diag(raw=7, unique=6, sport=5, cutoff=4, final=1, samples=["C <c>"]),
        None,  # dotaz s chybou nebo legacy adapter
    ]
    totals = ResearchEngine._aggregate_search_diagnostics(diags)
    assert totals["diagnostics_available"] is True
    assert totals["queries_with_diagnostics"] == 2
    assert totals["raw_results"] == 12
    assert totals["unique_urls"] == 10
    assert totals["sport_filtered"] == 9
    assert totals["cutoff_filtered"] == 7
    assert totals["identity_passed"] == 3
    assert len(totals["identity_dropped_samples"]) == 3
    # důvody vyřazení se odvozují z počtů (dedup/sport/cutoff/identity)
    assert totals["drop_reasons"]


def test_aggregate_empty_marks_diagnostics_unavailable():
    totals = ResearchEngine._aggregate_search_diagnostics([])
    assert totals["diagnostics_available"] is False
    assert totals["raw_results"] == 0
    assert totals["drop_reasons"] == []


def _make_result(**kwargs):
    return ResearchResult(task_id=1, execution_id="E1", status=ResearchStatus.NO_RESULT, **kwargs)


def test_to_dict_contains_diagnostics_and_metrics():
    metrics = ResearchMetrics(queries_count=3, queries_failed=1, raw_results_count=12, valid_claims_count=2)
    result = _make_result(metrics=metrics, diagnostics={"search": {"queries_planned": 3}})
    data = result.to_dict()
    assert data["metrics"]["queries_failed"] == 1
    assert data["metrics"]["raw_results_count"] == 12
    assert data["diagnostics"]["search"]["queries_planned"] == 3


@pytest.fixture
def task_db(tmp_path):
    db_file = str(tmp_path / "diag.db")
    from app.database.research_repository import ResearchRepository

    repo = ResearchRepository(db_path=db_file)
    with sqlite3.connect(db_file) as conn:
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (101, 'RUN-101', 'RUNNING', '2026-10-03T10:00:00')")
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1, 'Arsenal', 'arsenal'), (2, 'Chelsea', 'chelsea')")
        conn.execute("INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at) VALUES (50, 'Premier League', 1, 2, '2026-10-03T15:00:00')")
        conn.execute(
            """INSERT INTO research_tasks(
                id, run_id, run_db_id, match_id, task_uuid, domain, task_type, description,
                required, priority, capabilities_json, data_cutoff_at, home_team, away_team,
                competition, scheduled_at, status
            ) VALUES (1, 'RUN-101', 101, 50, 'TASK-50-ABSENCES_HOME-C1', 'ABSENCES_HOME',
                      'NEWS_COLLECTION', 'Absence Arsenal', 1, 90, '[]',
                      '2026-10-03T12:00:00', 'Arsenal', 'Chelsea', 'Premier League',
                      '2026-10-03T15:00:00', 'RUNNING')"""
        )
    return repo


def _task():
    from app.research.models import ResearchTask

    return ResearchTask(
        task_id=1, run_id=101, match_id=50, domain="ABSENCES_HOME",
        task_type="NEWS_COLLECTION", description="Absence Arsenal", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team="Arsenal", away_team="Chelsea",
        competition="Premier League", scheduled_at=datetime(2026, 10, 3, 15, 0, 0),
    )


BBC_URL = "https://www.bbc.com/sport/football/12345"
ARSENAL_URL = "https://www.arsenal.com/news/injury-update"


def _search_hits():
    return [
        {
            "title": "Arsenal Team News",
            "url": BBC_URL,
            "content": "Bukayo Saka is ruled out of Saturday match due to injury.",
            "published_at": "2026-10-02T10:00:00Z",
        },
        {
            "title": "Arsenal Official Team News",
            "url": ARSENAL_URL,
            "content": "Bukayo Saka is unavailable for selection.",
            "published_at": "2026-10-02T11:00:00Z",
        },
    ]


def _crawl_docs():
    return [
        {
            "status": "success",
            "url": BBC_URL,
            "title": "Arsenal Team News",
            "text": "Arsenal confirmed that Bukayo Saka is ruled out of Saturday match due to injury. The winger suffered a knock in training and will be unavailable for selection.",
            "published_at": "2026-10-02T10:00:00Z",
        },
        {
            "status": "success",
            "url": ARSENAL_URL,
            "title": "Arsenal Official Team News",
            "text": "Arsenal confirmed that Bukayo Saka is unavailable for selection this weekend after a knock in training.",
            "published_at": "2026-10-02T11:00:00Z",
        },
    ]


def test_success_result_carries_stage_counts(task_db):
    search_client = MagicMock()
    search_client.search.return_value = _search_hits()
    crawler = MagicMock()
    crawler.crawl.side_effect = _crawl_docs()

    engine = ResearchEngine(search_client=search_client, crawler=crawler, repository=task_db)
    result = engine.execute(_task())

    assert result.status == ResearchStatus.SUCCESS
    assert result.metrics.search_results_count >= 2
    assert result.metrics.sources_selected >= 2
    assert result.metrics.sources_crawled == 2
    assert result.metrics.documents_parsed == 2
    assert result.diagnostics["sources"]["crawled"] == 2
    assert result.diagnostics["sources"]["crawl_failed"] == 0
    assert result.diagnostics["claims"]["valid"] >= 1
    assert result.to_dict()["diagnostics"] == result.diagnostics


def test_crawl_failure_is_counted_with_sample(task_db):
    search_client = MagicMock()
    search_client.search.return_value = _search_hits()
    crawler = MagicMock()
    good, bad = _crawl_docs()
    crawler.crawl.side_effect = [good, {"status": "error", "url": ARSENAL_URL, "error": "HTTP 403"}]

    engine = ResearchEngine(search_client=search_client, crawler=crawler, repository=task_db)
    result = engine.execute(_task())

    assert result.metrics.crawl_failed_count == 1
    assert result.metrics.sources_crawled == 1
    assert result.diagnostics["sources"]["crawl_failed"] == 1
    assert result.diagnostics["sources"]["crawl_error_samples"]
    assert "403" in result.diagnostics["sources"]["crawl_error_samples"][0]


def test_empty_search_result_reports_zero_stages(task_db):
    search_client = MagicMock()
    search_client.search.return_value = []

    engine = ResearchEngine(search_client=search_client, crawler=MagicMock(), repository=task_db)
    result = engine.execute(_task())

    assert result.status == ResearchStatus.NO_RESULT
    assert result.metrics.search_results_count == 0
    assert result.diagnostics["search"]["diagnostics_available"] is False
    assert result.diagnostics["sources"]["selected"] == 0
    assert result.diagnostics["claims"]["valid"] == 0
    assert result.warnings  # důvod musí být viditelný i v textu


def test_crawled_document_without_evidence_yields_no_verified_claims(task_db, monkeypatch):
    search_client = MagicMock()
    search_client.search.return_value = _search_hits()
    crawler = MagicMock()
    crawler.crawl.side_effect = _crawl_docs()

    engine = ResearchEngine(search_client=search_client, crawler=crawler, repository=task_db)
    monkeypatch.setattr(engine.evidence_extractor, "extract_evidence", lambda *a, **k: [])
    result = engine.execute(_task())

    assert result.status == ResearchStatus.NO_RESULT
    assert result.metrics.documents_parsed == 2
    assert result.metrics.valid_claims_count == 0
    assert result.diagnostics["sources"]["documents_parsed"] == 2
    assert result.diagnostics["claims"]["valid"] == 0
