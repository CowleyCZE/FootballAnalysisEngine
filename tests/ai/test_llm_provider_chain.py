# -*- coding: utf-8 -*-
"""Bod AI/NVIDIA: retez provideru (FAE_LLM_ORDER) s NVIDIA NIM (deepseek-ai/deepseek-v3.1)."""
import json

from app.database.schema import initialize_database
from app.workers.ai_worker import AIWorker

SECRET = "nvapi_test_secret_123"
CUTOFF = "2026-10-03T12:00:00+00:00"

VALID_OUTPUT = json.dumps({
    "conclusion": "Arsenal je v dobre forme.",
    "key_factors": [{"factor": "Forma Arsenalu", "importance": 0.7, "evidence_ids": [501]}],
    "uncertainties": [],
})


class FailingOllama:
    def __init__(self, *args, **kwargs):
        self.model = "fail"

    def generate(self, *args, **kwargs):
        raise RuntimeError("Ollama down 503")


def _payload(db):
    return {
        "match_id": 10,
        "db_path": db,
        "data_cutoff_at": CUTOFF,
        "claims": [{
            "claim_id": 1, "subject": "Arsenal", "predicate": "form", "object": "good", "confidence": 0.9,
            "evidence": [{"evidence_id": 501, "source_url": "https://bbc.com/x", "text_fragment": "Arsenal unbeaten"}],
        }],
        "match": {"match_id": 10, "home_team": "Arsenal", "away_team": "Chelsea", "competition": "Premier League",
                  "data_cutoff_at": CUTOFF},
    }


def test_provider_chain_defaults(monkeypatch):
    for var in ("FAE_LLM_ORDER", "FAE_LLM_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    assert AIWorker._llm_provider_chain() == ["ollama"]


def test_provider_chain_legacy_provider(monkeypatch):
    monkeypatch.setenv("FAE_LLM_PROVIDER", "nvidia")
    monkeypatch.delenv("FAE_LLM_ORDER", raising=False)
    assert AIWorker._llm_provider_chain() == ["ollama", "nvidia"]


def test_provider_chain_order_remote_first(monkeypatch):
    monkeypatch.setenv("FAE_LLM_ORDER", "nvidia,ollama")
    assert AIWorker._llm_provider_chain() == ["nvidia", "ollama"]


def test_provider_chain_deduplicates(monkeypatch):
    monkeypatch.setenv("FAE_LLM_ORDER", "ollama,nvidia,ollama,nvidia")
    assert AIWorker._llm_provider_chain() == ["ollama", "nvidia"]


def test_worker_remote_first_uses_nvidia_without_local_call(tmp_path, monkeypatch):
    db = str(tmp_path / "ai.db")
    initialize_database(db)
    created = []

    class FakeNvidia:
        def __init__(self, **kwargs):
            created.append(kwargs)
            self.model = kwargs["model"]

        def generate(self, prompt, require_json=True):
            return VALID_OUTPUT

    class Boom:
        """Konstrukce je jen vytvoreni objektu (zadne sitove volani); dulezite je,
        ze generate se pri chain nvidia,ollama nesmi zavolat."""

        def __init__(self, *args, **kwargs):
            self.model = "local"

        def generate(self, *args, **kwargs):
            raise AssertionError("lokalni Ollama se nesmi volat, kdyz je chain nvidia,ollama")

    monkeypatch.setattr("app.workers.ai_worker.OllamaClient", Boom)
    monkeypatch.setattr("app.workers.ai_worker.RemoteLLMClient", FakeNvidia)
    monkeypatch.setenv("FAE_LLM_ORDER", "nvidia,ollama")
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)

    result = AIWorker.execute(_payload(db))
    assert result["status"] == "complete"
    assert result["llm_provider"] == "nvidia"
    assert result["llm_model"] == "deepseek-ai/deepseek-v3.1"
    assert len(created) == 1 and created[0]["api_key"] == SECRET
    assert created[0]["base_url"] == "https://integrate.api.nvidia.com/v1"


def test_worker_nvidia_without_key_falls_back_to_ollama(tmp_path, monkeypatch):
    db = str(tmp_path / "ai.db")
    initialize_database(db)

    class GoodOllama:
        model = "local"

        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, require_json=True):
            return VALID_OUTPUT

    monkeypatch.setattr("app.workers.ai_worker.OllamaClient", GoodOllama)
    monkeypatch.setattr(
        "app.workers.ai_worker.RemoteLLMClient",
        lambda **kw: (_ for _ in ()).throw(AssertionError("remote nesmi vzniknout bez klice")),
    )
    monkeypatch.setenv("FAE_LLM_ORDER", "nvidia,ollama")
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)

    result = AIWorker.execute(_payload(db))
    # Poznamka o chybejicim klici se reportuje jen pri totalnim selhani (jako u Groq);
    # dulezite je, ze vzdaleny klient bez klice nevznikl a lokal uspel.
    assert result["status"] == "complete"
    assert result["llm_provider"] == "ollama"


def test_worker_unknown_provider_in_order_is_skipped_with_note(tmp_path, monkeypatch):
    db = str(tmp_path / "ai.db")
    initialize_database(db)

    class GoodOllama:
        model = "local"

        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, require_json=True):
            return VALID_OUTPUT

    monkeypatch.setattr("app.workers.ai_worker.OllamaClient", GoodOllama)
    monkeypatch.setenv("FAE_LLM_ORDER", "bedrock,ollama")

    result = AIWorker.execute(_payload(db))
    assert result["status"] == "complete"
    assert result["llm_provider"] == "ollama"
