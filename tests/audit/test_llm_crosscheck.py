# -*- coding: utf-8 -*-
"""Bod Audit/LLM vrstva: volitelny LLM cross-check v AdversarialAuditor (fail-open,
FAE_AUDIT_LLM=1, default vypnuto; WARNING only, nikdy neovlivni score/status)."""
import json

import pytest

from app.audit.auditor import AdversarialAuditor

CUTOFF = "2026-10-03T12:00:00+00:00"

AI_ANALYSIS = {
    "status": "complete",
    "conclusion": "Arsenal je v dobre forme.",
    "key_factors": [{"factor": "Forma Arsenalu", "importance": 0.7, "evidence_ids": [501]}],
    "data_cutoff_at": CUTOFF,
    "match": {"match_id": 10, "data_cutoff_at": CUTOFF},
}

CLAIMS = [{
    "claim_id": 1, "subject": "Arsenal", "predicate": "form", "object": "good", "confidence": 0.9,
    "evidence": [{"evidence_id": 501, "source_url": "https://bbc.com/x", "text_fragment": "Arsenal unbeaten",
                  "published_at": "2026-10-01T10:00:00+00:00"}],
}]


class FakeLLM:
    def __init__(self, raw=None, error=None):
        self.raw = raw
        self.error = error
        self.prompts = []

    def generate(self, prompt, require_json=True):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.raw


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "audit.db")


def _run(db, tmp_path, llm=None, enabled=False, monkeypatch=None):
    if monkeypatch is not None:
        if enabled:
            monkeypatch.setenv("FAE_AUDIT_LLM", "1")
        else:
            monkeypatch.delenv("FAE_AUDIT_LLM", raising=False)
        monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    return AdversarialAuditor(db_path=db, log_dir=str(tmp_path / "logs"), llm_client=llm).audit(
        match_id=10, ai_run_id="ai-1", ai_analysis=dict(AI_ANALYSIS),
        claims=json.loads(json.dumps(CLAIMS)), statistics={},
        data_cutoff_at=CUTOFF,
    )


def test_llm_crosscheck_disabled_by_default(db, tmp_path, monkeypatch):
    llm = FakeLLM(raw='{"issues": [{"description": "x", "evidence_ids": []}]}')

    def boom(*a, **kw):
        raise AssertionError("LLM se nesmi volat, kdyz je FAE_AUDIT_LLM vypnuto")

    llm.generate = boom
    result = _run(db, tmp_path, llm=llm, monkeypatch=monkeypatch)
    assert not any(i["type"] == "llm_crosscheck" for i in result["issues"])


def test_llm_crosscheck_adds_warning_issues_without_changing_score(db, tmp_path, monkeypatch):
    llm = FakeLLM(raw=json.dumps({"issues": [
        {"description": "Zaver zminuje zraneni hrace bez podpory v evidenci.", "evidence_ids": [501]},
        {"description": "", "evidence_ids": []},
    ]}))
    baseline = _run(db, tmp_path, llm=FakeLLM(raw='{"issues": []}'), monkeypatch=monkeypatch)
    result = _run(str(tmp_path / "audit2.db"), tmp_path, llm=llm, enabled=True, monkeypatch=monkeypatch)

    llm_issues = [i for i in result["issues"] if i["type"] == "llm_crosscheck"]
    assert len(llm_issues) == 1
    assert llm_issues[0]["severity"] == "WARNING"
    assert llm_issues[0]["requires_research"] is False
    assert result["audit_score"] == baseline["audit_score"]
    assert result["status"] == baseline["status"]
    assert result["research_jobs"] == baseline["research_jobs"]
    assert llm.prompts and "adversari" in llm.prompts[0]


def test_llm_crosscheck_parses_think_wrapped_output(db, tmp_path, monkeypatch):
    raw = "<think" + ">uvaha</think" + ">" + json.dumps({"issues": [
        {"description": "Kontradikce s tipem modelu.", "evidence_ids": []}]})
    llm = FakeLLM(raw=raw)
    result = _run(str(tmp_path / "audit3.db"), tmp_path, llm=llm, enabled=True, monkeypatch=monkeypatch)
    assert any(i["type"] == "llm_crosscheck" for i in result["issues"])


def test_llm_crosscheck_failure_is_fail_open(db, tmp_path, monkeypatch):
    llm = FakeLLM(error=RuntimeError("Vzdaleny LLM selhal: HTTP 429"))
    baseline = _run(str(tmp_path / "audit4.db"), tmp_path, llm=FakeLLM(raw='{"issues": []}'), monkeypatch=monkeypatch)
    result = _run(str(tmp_path / "audit5.db"), tmp_path, llm=llm, enabled=True, monkeypatch=monkeypatch)
    assert not any(i["type"] == "llm_crosscheck" for i in result["issues"])
    assert result["audit_score"] == baseline["audit_score"]
    assert result["status"] == baseline["status"]


def test_llm_crosscheck_skipped_for_insufficient_data(db, tmp_path, monkeypatch):
    llm = FakeLLM(raw='{"issues": []}')

    def boom(*a, **kw):
        raise AssertionError("insufficient_data se nescrosscheckuje")

    llm.generate = boom
    analysis = dict(AI_ANALYSIS, status="insufficient_data")
    result = AdversarialAuditor(db_path=db, log_dir=str(tmp_path / "logs"), llm_client=llm).audit(
        match_id=10, ai_run_id="ai-1", ai_analysis=analysis,
        claims=json.loads(json.dumps(CLAIMS)), statistics={}, data_cutoff_at=CUTOFF,
    )
    assert not any(i["type"] == "llm_crosscheck" for i in result["issues"])


def test_llm_crosscheck_without_key_and_client_is_skipped(db, tmp_path, monkeypatch):
    result = _run(str(tmp_path / "audit6.db"), tmp_path, llm=None, enabled=True, monkeypatch=monkeypatch)
    assert not any(i["type"] == "llm_crosscheck" for i in result["issues"])


def test_llm_crosscheck_caps_issues_at_five(db, tmp_path, monkeypatch):
    raw = json.dumps({"issues": [{"description": f"Nalez {n}", "evidence_ids": []} for n in range(9)]})
    llm = FakeLLM(raw=raw)
    result = _run(str(tmp_path / "audit7.db"), tmp_path, llm=llm, enabled=True, monkeypatch=monkeypatch)
    assert len([i for i in result["issues"] if i["type"] == "llm_crosscheck"]) == 5
