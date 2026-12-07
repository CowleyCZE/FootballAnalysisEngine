"""Interní search endpoint: špatný data_cutoff_at → 400, rozbitý SEARXNG_TIMEOUT → fallback."""
import pytest
from fastapi.testclient import TestClient

import app.api.server as server_module

AUTH = {"X-Worker-Token": "test-secret-token"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WORKER_API_TOKEN", "test-secret-token")
    return TestClient(server_module.app)


def test_internal_search_rejects_invalid_cutoff(client):
    response = client.post(
        "/api/internal/search",
        json={"query": "Sparta Praha fotbal", "data_cutoff_at": "nejsem-datum"},
        headers=AUTH,
    )
    assert response.status_code == 400
    assert "data_cutoff_at" in response.json()["detail"]


def test_searxng_timeout_fallbacks(monkeypatch):
    monkeypatch.setenv("SEARXNG_TIMEOUT", "nejsem-cislo")
    assert server_module._searxng_timeout() == 30.0
    monkeypatch.setenv("SEARXNG_TIMEOUT", "-5")
    assert server_module._searxng_timeout() == 30.0
    monkeypatch.setenv("SEARXNG_TIMEOUT", "12.5")
    assert server_module._searxng_timeout() == 12.5
    monkeypatch.delenv("SEARXNG_TIMEOUT")
    assert server_module._searxng_timeout() == 30.0
