"""TODO bod 7 – opravný pokus mění variantu dotazů.

`QueryBuilder.build_queries` rotuje pořadí dotazů podle `attempt_number`,
takže truncation na `max_queries` vybere jinou sadu dotazů než předchozí
pokus a oprava není jen opakováním stejného NO_RESULT.
"""
from datetime import datetime

from app.research.models import ResearchTask
from app.research.query_builder import QueryBuilder


CUTOFF = datetime(2026, 10, 3, 12, 0, 0)


def _task(attempt_number=1):
    return ResearchTask(
        task_id=1, run_id=101, match_id=50, domain="TEAM_PROFILE_HOME",
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team="Sparta Praha",
        away_team="Slavia Praha", competition="Chance Liga",
        scheduled_at=datetime(2026, 10, 3, 15, 0, 0),
        attempt_number=attempt_number,
    )


def test_first_attempt_keeps_interleaved_order():
    qb = QueryBuilder()
    base = qb.build_queries(_task(attempt_number=1))
    assert base
    assert base == qb.build_queries(_task(attempt_number=1))


def test_repair_attempt_rotates_query_order():
    qb = QueryBuilder()
    base = qb.build_queries(_task(attempt_number=1))
    rotated = qb.build_queries(_task(attempt_number=2))
    assert len(rotated) == len(base)
    assert rotated != base
    assert sorted(q["query"] for q in rotated) == sorted(q["query"] for q in base)


def test_rotation_cycles_for_higher_attempts():
    qb = QueryBuilder()
    base = qb.build_queries(_task(attempt_number=1))
    n = len(base)
    attempt = qb.build_queries(_task(attempt_number=n + 1))
    assert attempt == base
