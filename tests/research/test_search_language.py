# -*- coding: utf-8 -*-
"""Jazyk SearXNG dotazu podle sout\u011b\u017ee (b\u011bh 8. 12. 2026, docs/cli_report_2026-12-08c.md).

language=all vedl u Bing k mezin\u00e1rodn\u00edmu \u0161umu (zh-Hant, fr, nl) a k 0 v\u00fdsledk\u016fm
i pro jednoduch\u00e9 dotazy typu \u201ePardubice fotbal\u201c. \u010cesk\u00e9 sout\u011b\u017ee mus\u00ed hledat
s language=cs-CZ (config/search_language.yaml, env FAE_SEARCH_LANGUAGE p\u0159ep\u00ed\u0161e).
"""
from datetime import datetime
from unittest.mock import MagicMock

from app.research.engine import ResearchEngine
from app.research.models import ResearchTask


def _task(competition="Chance Liga", domain="ABSENCES_HOME"):
    return ResearchTask(
        task_id=3, run_id=301, match_id=70, domain=domain,
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=datetime(2026, 12, 7, 12, 0, 0),
        home_team="Mlad\u00e1 Boleslav", away_team="Pardubice",
        competition=competition, scheduled_at=datetime(2026, 12, 12, 15, 0, 0),
    )


def test_czech_competition_uses_czech_language():
    assert ResearchEngine._search_language(_task("Chance Liga")) == "cs-CZ"


def test_czech_competition_matching_is_case_insensitive():
    assert ResearchEngine._search_language(_task("chance liga")) == "cs-CZ"


def test_unknown_competition_defaults_to_all():
    assert ResearchEngine._search_language(_task("Premier League")) == "all"


def test_empty_competition_defaults_to_all():
    assert ResearchEngine._search_language(_task("")) == "all"


def test_env_overrides_config(monkeypatch):
    monkeypatch.setenv("FAE_SEARCH_LANGUAGE", "en")
    assert ResearchEngine._search_language(_task("Chance Liga")) == "en"


def test_search_one_passes_language_to_adapter():
    adapter = MagicMock()
    adapter.search.return_value = []
    engine = ResearchEngine(search_adapter=adapter, repository=MagicMock())
    engine._search_one(_task(), {"query": "Mlad\u00e1 Boleslav fotbal", "type": "DISCOVERY"})
    assert adapter.search.call_args.kwargs["language"] == "cs-CZ"
