# -*- coding: utf-8 -*-
"""FAILED research \u00falohy mus\u00ed obsahovat kontext SearXNG engin\u016f (b\u011bh 18. kola 7. 12. 2026).

Kdy\u017e v\u0161echny dotazy sel\u017eou (CAPTCHA/blokace engin\u016f), error_text \u00falohy d\u0159\u00edve obsahoval
jen typ v\u00fdjimky. Nyn\u00ed obsahuje i jm\u00e9na neodpov\u00eddaj\u00edc\u00edch engin\u016f a odkaz na
scripts/configure_searxng.py, aby bylo revertovan\u00e9 konfigurace SearXNG okam\u017eit\u011b vid\u011bt.
"""
import sqlite3
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.research.engine import ResearchEngine
from app.research.models import ResearchStatus
from app.search.models import SearchDiagnostics
from app.search.searxng_client import SearXNGResponseError


CUTOFF = datetime(2026, 12, 7, 12, 0, 0)


@pytest.fixture
def task_db(tmp_path):
    db_file = str(tmp_path / "failed_detail.db")
    from app.database.research_repository import ResearchRepository

    repo = ResearchRepository(db_path=db_file)
    with sqlite3.connect(db_file) as conn:
        conn.execute("INSERT INTO runs(id, run_id, status, started_at) VALUES (201, 'RUN-201', 'RUNNING', '2026-12-07T10:00:00')")
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1, 'Sparta', 'sparta'), (2, 'Banik', 'banik')")
        conn.execute("INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at) VALUES (60, 'Chance Liga', 1, 2, '2026-12-07T15:00:00')")
        conn.execute(
            """INSERT INTO research_tasks(
                id, run_id, run_db_id, match_id, task_uuid, domain, task_type, description,
                required, priority, capabilities_json, data_cutoff_at, home_team, away_team,
                competition, scheduled_at, status
            ) VALUES (2, 'RUN-201', 201, 60, 'TASK-60-ABSENCES_HOME-C1', 'ABSENCES_HOME',
                      'NEWS_COLLECTION', 'Absence Sparta', 1, 90, '[]',
                      '2026-12-07T12:00:00', 'Sparta', 'Banik', 'Chance Liga',
                      '2026-12-07T15:00:00', 'RUNNING')"""
        )
    return repo


def _task():
    from app.research.models import ResearchTask

    return ResearchTask(
        task_id=2, run_id=201, match_id=60, domain="ABSENCES_HOME",
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team="Sparta", away_team="Banik",
        competition="Chance Liga", scheduled_at=datetime(2026, 12, 7, 15, 0, 0),
    )


class _RaisingAdapter:
    last_diagnostics = None

    def search(self, query, **kwargs):
        raise SearXNGResponseError(
            "SearXNG returned invalid JSON (HTTP 200, content-type=text/html) (anti-bot/CAPTCHA page)"
        )


class _MixedAdapter:
    """Prvn\u00ed dotaz sel\u017ee v\u00fdjimkou, druh\u00fd vr\u00e1t\u00ed 0 v\u00fdsledk\u016f s diagnostikou engin\u016f."""

    last_diagnostics = None

    def __init__(self):
        self.calls = 0

    def search(self, query, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise SearXNGResponseError("SearXNG returned invalid JSON (HTTP 200, content-type=text/html)")
        return []

    @property
    def last_diagnostics_after(self):
        return None


def test_failed_detail_contains_searxng_hint(task_db):
    engine = ResearchEngine(search_adapter=_RaisingAdapter(), crawler=MagicMock(), repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.FAILED
    assert result.reason_code == "ENGINE_OUTAGE"
    assert result.retriable is True
    warning = "; ".join(result.warnings)
    assert "SearXNGResponseError" in warning
    assert "configure_searxng.py" in warning


def test_failed_detail_contains_unresponsive_engine_names(task_db):
    adapter = _MixedAdapter()

    def search(self, query, **kwargs):
        return adapter.search(query, **kwargs)

    diag = SearchDiagnostics(
        query="q", raw_count=0, normalized_count=0, dedup_count=0,
        sport_filtered_count=0, cutoff_filtered_count=0,
        identity_filtered_count=0, relevance_filtered_count=0, final_count=0,
        unresponsive_engines=["duckduckgo", "yahoo"],
        engine_errors=["duckduckgo (CAPTCHA / Suspended)", "yahoo (Suspended: HTTP error)"],
    )
    adapter.last_diagnostics = diag
    engine = ResearchEngine(search_adapter=adapter, crawler=MagicMock(), repository=task_db)
    result = engine.execute(_task())
    assert result.status == ResearchStatus.FAILED
    warning = "; ".join(result.warnings)
    assert "duckduckgo (CAPTCHA / Suspended)" in warning
    assert "yahoo (Suspended: HTTP error)" in warning
    assert "configure_searxng.py" in warning
