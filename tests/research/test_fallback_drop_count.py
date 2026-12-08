# -*- coding: utf-8 -*-
"""Po\u010d\u00edt\u00e1n\u00ed vy\u0159azen\u00fdch v\u00fdsledk\u016f ve fallback logu (b\u011bh 20261208_180236, task 1552).

Fallback log d\u0159\u00edve po\u010d\u00edtal jen dropy z diag.final_count (identity filtr ve
SearchEngine), ale ne prefilter zm\u00ednky t\u00fdmu v _search_one: raw=10,
vyrazeno filtry=0, pouzito=0. Nov\u011b se po\u010d\u00edt\u00e1 rozd\u00edl raw vs. pou\u017eit\u00e9 v\u00fdsledky.
"""
import logging
import sqlite3
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.research.engine import ResearchEngine
from app.research.models import ResearchStatus


CUTOFF = datetime(2026, 12, 7, 12, 0, 0)


class _RawTenAdapter:
    """V\u0161echny dotazy vrac\u00ed 0 pou\u017eit\u00fdch v\u00fdsledk\u016f, diag hl\u00e1s\u00ed raw_count=10
    a final_count=10 (drop a\u017e v prefilteru zm\u00ednky t\u00fdmu v _search_one)."""

    def __init__(self):
        self.n = 0

    @property
    def last_diagnostics(self):
        return SimpleNamespace(
            raw_count=10, final_count=10, drop_reasons=[], engine_errors=[],
        )

    def search(self, query, **kwargs):
        self.n += 1
        return []


@pytest.fixture
def task_db(tmp_path):
    db_file = str(tmp_path / "fallback_drops.db")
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
            ) VALUES (3, 'RUN-301', 301, 70, 'TASK-70-ABSENCES_HOME-D1', 'ABSENCES_HOME',
                      'NEWS_COLLECTION', 'Absence Mlada Boleslav', 1, 90, '[]',
                      '2026-12-07T12:00:00', 'Mlada Boleslav', 'Pardubice', 'Chance Liga',
                      '2026-12-12T15:00:00', 'RUNNING')"""
        )
    return repo


def test_fallback_log_counts_prefilter_drops(task_db, caplog):
    from app.research.models import ResearchTask

    task = ResearchTask(
        task_id=3, run_id=301, match_id=70, domain="ABSENCES_HOME",
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team="Mlad\u00e1 Boleslav",
        away_team="Pardubice", competition="Chance Liga",
        scheduled_at=datetime(2026, 12, 12, 15, 0, 0),
    )
    engine = ResearchEngine(search_adapter=_RawTenAdapter(), repository=task_db)
    with caplog.at_level(logging.INFO, logger="app.research.engine"):
        result = engine.execute(task)
    assert result.status == ResearchStatus.NO_RESULT
    fallback_logs = [
        r.getMessage() for r in caplog.records
        if r.getMessage().startswith("Fallback: task 3 - ")
    ]
    assert fallback_logs, "fallback log mus\u00ed existovat"
    # 4 fallback dotazy x raw=10; v\u0161e vy\u0159azeno (drop a\u017e v prefilteru, ne v diag.final_count).
    assert "raw=40" in fallback_logs[-1]
    assert "vyrazeno filtry=40" in fallback_logs[-1]
    assert "pouzito=0" in fallback_logs[-1]
