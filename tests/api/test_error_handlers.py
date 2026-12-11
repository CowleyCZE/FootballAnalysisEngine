# -*- coding: utf-8 -*-
"""Sjednocené strukturované error odpovedi API (TODO bod 33, 12. 12. 2026).

sqlite3.Error -> 503 {"error", "code": "DB_ERROR"},
ValueError -> 400 {"error", "code": "INVALID_INPUT"}.
"""
import sqlite3

import pytest
from fastapi.testclient import TestClient

import app.api.server as server_module
from app.database.schema import initialize_database


@pytest.fixture
def api_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "err_api.db")
    monkeypatch.setattr(server_module, "DB_PATH", db_file)
    monkeypatch.setenv("WORKER_API_TOKEN", "test-secret-token")
    initialize_database(db_file)
    return db_file


AUTH = {"X-Worker-Token": "test-secret-token"}


def test_db_error_returns_503_structured(api_db, monkeypatch):
    def _boom(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(server_module.JobQueue, "claim_job", _boom)
    client = TestClient(server_module.app)
    resp = client.post("/api/jobs/claim", json={"worker_id": "w1", "capabilities": []},
                       headers=AUTH)
    assert resp.status_code == 503
    body = resp.json()
    assert body["code"] == "DB_ERROR"
    assert "database is locked" in body["error"]


def test_value_error_returns_400_structured(api_db, monkeypatch):
    def _boom(*args, **kwargs):
        raise ValueError("invalid worker payload")

    monkeypatch.setattr(server_module.JobQueue, "claim_job", _boom)
    client = TestClient(server_module.app)
    resp = client.post("/api/jobs/claim", json={"worker_id": "w1", "capabilities": []},
                       headers=AUTH)
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "INVALID_INPUT"
    assert "invalid worker payload" in body["error"]


def test_claim_endpoint_still_works(api_db):
    client = TestClient(server_module.app)
    resp = client.post("/api/jobs/claim", json={"worker_id": "w1", "capabilities": []},
                       headers=AUTH)
    assert resp.status_code == 200
    assert resp.json()["status"] == "no_job"
