# -*- coding: utf-8 -*-
"""Logování oříznutí kontextu v ContextBuilderu (TODO bod 39, 12. 12. 2026).

Uživatel 8GB notebooku vidí v AI worker logu explicitně, kolik
claims/evidence bylo oříznuto a jaké limity platí.
"""
import logging

from app.ai.context_builder import ContextBuilder


def _claim(cid, predicate="injury", evidence_count=0, confidence=0.9):
    return {
        "id": cid,
        "subject": "Tým A",
        "predicate": predicate,
        "object": "hodnota",
        "confidence": confidence,
        "status": "VALID",
        "evidence": [{"source_url": f"https://example.com/{cid}-{i}",
                      "text_fragment": "x" * 50} for i in range(evidence_count)],
    }


def test_trimming_logged_for_excess_claims(caplog):
    cb = ContextBuilder(db_path=None)
    claims = [_claim(i) for i in range(10)]

    with caplog.at_level(logging.INFO, logger="app.ai.context_builder"):
        result = cb.build_context({"match_id": None, "home_team": "A", "away_team": "B"},
                                  claims=claims, statistics={}, max_claims=3)

    assert len(result["claims"]) == 3
    msgs = [r.getMessage() for r in caplog.records if "oříznuto" in r.getMessage()]
    assert any("nad limit max_claims=3" in m and "vstup 10" in m for m in msgs)


def test_trimming_logged_for_excess_evidence(caplog):
    cb = ContextBuilder(db_path=None)
    claims = [_claim(1, evidence_count=5)]

    with caplog.at_level(logging.INFO, logger="app.ai.context_builder"):
        result = cb.build_context({"match_id": None}, claims=claims, statistics={},
                                  max_claims=10, max_evidence_per_claim=2)

    ev = result["claims"][0]["evidence"]
    assert len(ev) == 2
    msgs = [r.getMessage() for r in caplog.records if "evidence" in r.getMessage()]
    assert any("3 evidence" in m and "max 2 na claim" in m for m in msgs)


def test_no_log_when_nothing_trimmed(caplog):
    cb = ContextBuilder(db_path=None)
    claims = [_claim(1)]

    with caplog.at_level(logging.INFO, logger="app.ai.context_builder"):
        cb.build_context({"match_id": None}, claims=claims, statistics={}, max_claims=10)

    msgs = [r.getMessage() for r in caplog.records if "oříznuto" in r.getMessage()]
    assert msgs == []
