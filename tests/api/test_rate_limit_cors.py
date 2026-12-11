# -*- coding: utf-8 -*-
"""Rate limit a CORS allowlist (TODO bod 41, 12. 12. 2026)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.server as server_module


@pytest.fixture(autouse=True)
def _clean_buckets():
    server_module._reset_rate_limits()
    yield
    server_module._reset_rate_limits()


@pytest.fixture
def api_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "rl_api.db")
    monkeypatch.setattr(server_module, "DB_PATH", db_file)
    monkeypatch.setenv("WORKER_API_TOKEN", "test-secret-token")
    from app.database.schema import initialize_database
    initialize_database(db_file)
    return db_file


AUTH = {"X-Worker-Token": "test-secret-token"}


def test_rate_limit_returns_429(api_db, monkeypatch):
    monkeypatch.setattr(server_module, "_RATE_LIMIT_MAX", 2)
    client = TestClient(server_module.app)
    for _ in range(2):
        r = client.post("/api/analysis/start", json={"match_id": 1}, headers=AUTH)
        assert r.status_code != 429
    r = client.post("/api/analysis/start", json={"match_id": 1}, headers=AUTH)
    assert r.status_code == 429
    body = r.json()
    assert body["detail"]["code"] == "RATE_LIMITED"


def test_rate_limit_resets(api_db, monkeypatch):
    monkeypatch.setattr(server_module, "_RATE_LIMIT_MAX", 1)
    client = TestClient(server_module.app)
    r1 = client.post("/api/analysis/start", json={"match_id": 1}, headers=AUTH)
    r2 = client.post("/api/analysis/start", json={"match_id": 1}, headers=AUTH)
    assert r1.status_code != 429
    assert r2.status_code == 429
    server_module._reset_rate_limits()
    r3 = client.post("/api/analysis/start", json={"match_id": 1}, headers=AUTH)
    assert r3.status_code != 429


def test_cors_allowlist_configuration():
    app = FastAPI()
    server_module._configure_cors(app, [])
    # prázdný allowlist = žádné CORS middleware (bezpečné same-only)
    assert not any(m.cls.__name__ == "CORSMiddleware" for m in app.user_middleware)

    server_module._configure_cors(app, ["http://localhost:3000", " https://fae.local "])
    names = [m.cls.__name__ for m in app.user_middleware]
    assert names.count("CORSMiddleware") == 1

    client = TestClient(app)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    resp = client.get("/ping", headers={"Origin": "https://fae.local"})
    assert resp.headers.get("access-control-allow-origin") == "https://fae.local"
    resp2 = client.get("/ping", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in resp2.headers
