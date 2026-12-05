"""TODO bod 8 – strojově čitelné kategorie důvodů a retryability research výsledku."""
import sqlite3
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.research.engine import ResearchEngine
from app.research.models import ResearchStatus
from app.research.reason_codes import ResearchReason, reason_retriable
from app.search.models import SearchDiagnostics


CUTOFF = datetime(2026, 10, 3, 12, 0, 0)
BBC_URL = "https://www.bbc.com/sport/football/12345"
ARSENAL_URL = "https://www.arsenal.com/news/injury-update"


def test_retriable_reasons_are_technical_only():
    assert reason_retriable(ResearchReason.EMPTY_SEARCH) is True
    assert reason_retriable(ResearchReason.ENGINE_OUTAGE) is True
    assert reason_retriable(ResearchReason.SOURCE_FETCH_ERROR) is True
    assert reason_retriable(ResearchReason.FILTERED_OUT) is False
    assert reason_retriable(ResearchReason.SOURCE_POLICY) is False
    assert reason_retriable(ResearchReason.PARSE_ERROR) is False
    assert reason_retriable(ResearchReason.INSUFFICIENT_EVIDENCE) is False
    assert reason_retriable(ResearchReason.LEGITIMATE_NOT_FOUND) is False
    assert reason_retriable(None) is False


class _DiagAdapter:
    """Adapter vracející pevné výsledky i SearchDiagnostics (jako SearchEngine)."""

    def __init__(self, results, diag):
        self._results = results
        self._diag = diag
        self.last_diagnostics = diag

    def search(self, query, **kwargs):
        return self._results


def _diag(raw, final, cutoff=0, sport=0, unique=None):
    unique = unique if unique is not None else raw
    return SearchDiagnostics(
        query="q", raw_count=raw, normalized_count=raw, dedup_count=unique,
        sport_filtered_count=sport or raw, cutoff_filtered_count=cutoff or raw,
        identity_filtered_count=final, relevance_filtered_count=final, final_count=final,
    )


@pytest.fixture
def task_db(tmp_path):
    db_file = str(tmp_path / "reason.db")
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


def _task(domain="ABSENCES_HOME"):
    from app.research.models import ResearchTask

    return ResearchTask(
        task_id=1, run_id=101, match_id=50, domain=domain,
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team="Arsenal", away_team="Chelsea",
        competition="Premier League", scheduled_at=datetime(2026, 10, 3, 15, 0, 0),
    )


def test_empty_search_reason_is_retriable(task_db):
    engine = ResearchEngine(
        search_adapter=_DiagAdapter([], _diag(raw=0, final=0)),
        crawler=MagicMock(), repository=task_db,
    )
    result = engine.execute(_task())
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == ResearchReason.EMPTY_SEARCH.value
    assert result.retriable is True
    assert result.to_dict()["reason_code"] == "EMPTY_SEARCH"


def test_filtered_out_reason_is_not_retriable(task_db):
    engine = ResearchEngine(
        search_adapter=_DiagAdapter([], _diag(raw=6, final=0)),
        crawler=MagicMock(), repository=task_db,
    )
    result = engine.execute(_task())
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == ResearchReason.FILTERED_OUT.value
    assert result.retriable is False


def test_source_fetch_error_reason(task_db):
    class _Adapter:
        last_diagnostics = None

        def search(self, query, **kwargs):
            return [
                MagicMock(title="t1", url=BBC_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T10:00:00Z"),
                MagicMock(title="t2", url=ARSENAL_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T11:00:00Z"),
            ]

    crawler = MagicMock()
    crawler.crawl.return_value = {"status": "error", "url": BBC_URL, "error": "HTTP 403"}
    engine = ResearchEngine(search_adapter=_Adapter(), crawler=crawler, repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == ResearchReason.SOURCE_FETCH_ERROR.value
    assert result.retriable is True


def test_parse_error_reason(task_db):
    class _Adapter:
        last_diagnostics = None

        def search(self, query, **kwargs):
            return [
                MagicMock(title="t1", url=BBC_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T10:00:00Z"),
                MagicMock(title="t2", url=ARSENAL_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T11:00:00Z"),
            ]

    crawler = MagicMock()
    crawler.crawl.return_value = {"status": "success", "url": BBC_URL, "title": "t", "text": "kratky", "published_at": "2026-10-02T10:00:00Z"}
    engine = ResearchEngine(search_adapter=_Adapter(), crawler=crawler, repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == ResearchReason.PARSE_ERROR.value
    assert result.retriable is False


def test_insufficient_evidence_reason(task_db, monkeypatch):
    class _Adapter:
        last_diagnostics = None

        def search(self, query, **kwargs):
            return [
                MagicMock(title="t1", url=BBC_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T10:00:00Z"),
                MagicMock(title="t2", url=ARSENAL_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T11:00:00Z"),
            ]

    crawler = MagicMock()
    crawler.crawl.return_value = {
        "status": "success", "url": BBC_URL, "title": "t",
        "text": "Arsenal confirmed that Bukayo Saka is ruled out of Saturday match due to injury. The winger suffered a knock in training and will be unavailable for selection.",
        "published_at": "2026-10-02T10:00:00Z",
    }
    engine = ResearchEngine(search_adapter=_Adapter(), crawler=crawler, repository=task_db)
    monkeypatch.setattr(engine.evidence_extractor, "extract_evidence", lambda *a, **k: [])
    result = engine.execute(_task(domain="TEAM_PROFILE_HOME"))
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == ResearchReason.INSUFFICIENT_EVIDENCE.value
    assert result.retriable is False


def test_legitimate_not_found_for_absences(task_db, monkeypatch):
    class _Adapter:
        last_diagnostics = None

        def search(self, query, **kwargs):
            return [
                MagicMock(title="t1", url=BBC_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T10:00:00Z"),
                MagicMock(title="t2", url=ARSENAL_URL, content="c", score=1.0, relevance=9, source_type="news", published_at="2026-10-02T11:00:00Z"),
            ]

    crawler = MagicMock()
    crawler.crawl.return_value = {
        "status": "success", "url": BBC_URL, "title": "t",
        "text": "Arsenal confirmed that Bukayo Saka is ruled out of Saturday match due to injury. The winger suffered a knock in training and will be unavailable for selection.",
        "published_at": "2026-10-02T10:00:00Z",
    }
    engine = ResearchEngine(search_adapter=_Adapter(), crawler=crawler, repository=task_db)
    monkeypatch.setattr(engine.evidence_extractor, "extract_evidence", lambda *a, **k: [])
    result = engine.execute(_task(domain="ABSENCES_HOME"))
    assert result.status == ResearchStatus.NO_RESULT
    assert result.reason_code == ResearchReason.LEGITIMATE_NOT_FOUND.value
    assert result.retriable is False


def test_engine_outage_reason_on_all_queries_failed(task_db):
    class _Adapter:
        last_diagnostics = None

        def search(self, query, **kwargs):
            raise TimeoutError("SearXNG timeout")

    engine = ResearchEngine(search_adapter=_Adapter(), crawler=MagicMock(), repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.FAILED
    assert result.reason_code == ResearchReason.ENGINE_OUTAGE.value
    assert result.retriable is True
