"""Idempotence /api/jobs/{id}/result a grouping důkazů v /api/analysis/{run_id}/result."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

import app.api.server as server_module
from app.database.schema import initialize_database

AUTH_HEADERS = {"X-Worker-Token": "test-secret-token"}


@pytest.fixture
def api_test_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_api.db")
    monkeypatch.setattr(server_module, "DB_PATH", db_file)
    monkeypatch.setenv("WORKER_API_TOKEN", "test-secret-token")
    initialize_database(db_file)

    conn = sqlite3.connect(db_file)
    conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1, 'Real Madrid', 'real_madrid'), (2, 'Barcelona', 'barcelona')")
    conn.execute("INSERT INTO competitions(id, name, country) VALUES (1, 'La Liga', 'Spain')")
    conn.execute("INSERT INTO matches(id, competition, competition_id, home_team_id, away_team_id, scheduled_at, status) VALUES (101, 'La Liga', 1, 1, 2, '2026-10-15T18:00:00+00:00', 'RESOLVED')")
    conn.commit()
    conn.close()
    return db_file


def _register_and_claim(client, worker_id="w1"):
    client.post("/api/workers/register", json={
        "worker_id": worker_id, "worker_name": "notebook", "worker_version": "1.0",
        "capabilities": ["RESEARCH", "STATISTICS"],
    }, headers=AUTH_HEADERS)
    claim_resp = client.post("/api/jobs/claim", json={
        "worker_id": worker_id, "capabilities": ["RESEARCH", "STATISTICS"],
    }, headers=AUTH_HEADERS)
    assert claim_resp.json()["status"] == "job_assigned"
    return claim_resp.json()["job"]["id"]


def test_duplicate_job_result_is_idempotent(api_test_db):
    client = TestClient(server_module.app)
    client.post("/api/analysis/start", json={"match_id": 101}, headers=AUTH_HEADERS)
    job_id = _register_and_claim(client)

    first = client.post(f"/api/jobs/{job_id}/result", json={
        "worker_id": "w1", "status": "SUCCESS", "result": {"status": "ok"},
    }, headers=AUTH_HEADERS)
    assert first.status_code == 200
    assert first.json()["status"] == "ok"

    duplicate = client.post(f"/api/jobs/{job_id}/result", json={
        "worker_id": "w1", "status": "SUCCESS", "result": {"status": "hacked"},
    }, headers=AUTH_HEADERS)
    assert duplicate.status_code == 200
    assert duplicate.json()["status"] == "already_finished"

    with sqlite3.connect(api_test_db) as conn:
        stored = conn.execute("SELECT result_json FROM jobs WHERE job_id = ?", (job_id,)).fetchone()[0]
    assert "hacked" not in stored


def test_result_endpoint_groups_evidence_per_claim(api_test_db):
    client = TestClient(server_module.app)
    start_resp = client.post("/api/analysis/start", json={"match_id": 101}, headers=AUTH_HEADERS)
    run_id = start_resp.json()["run_id"]

    with sqlite3.connect(api_test_db) as conn:
        run_db_id = conn.execute("SELECT id FROM runs WHERE run_id = ?", (run_id,)).fetchone()[0]
        conn.execute(
            "INSERT INTO documents(id, url, content_hash, title, retrieved_at) VALUES (1, 'https://example.com/a', 'h1', 'A', '2026-10-01T00:00:00+00:00'),"
            " (2, 'https://example.com/b', 'h2', 'B', '2026-10-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO evidence(id, document_id, evidence_type, quoted_text, extracted_value) VALUES"
            " (1, 1, 'quote', 'text-a1', 'v1'), (2, 1, 'quote', 'text-a2', 'v2'), (3, 2, 'quote', 'text-b1', 'v3')"
        )
        conn.execute(
            "INSERT INTO claims(id, run_id, match_id, claim_text, claim_type, status, confidence) VALUES"
            " (11, ?, 101, 'claim 11', 'FORM', 'VERIFIED', 0.9), (12, ?, 101, 'claim 12', 'FORM', 'UNVERIFIED', 0.4)",
            (run_db_id, run_db_id),
        )
        conn.execute("INSERT INTO claim_evidence(claim_id, evidence_id) VALUES (11, 1), (11, 2), (12, 3)")
        conn.commit()

    resp = client.get(f"/api/analysis/{run_id}/result", headers=AUTH_HEADERS)
    assert resp.status_code == 200
    claims = resp.json()["claims"]
    by_id = {c["claim_id"]: c for c in claims}
    assert len(by_id[11]["evidence"]) == 2
    assert len(by_id[12]["evidence"]) == 1
    assert by_id[11]["evidence"][0]["source_url"] == "https://example.com/a"
    assert by_id[12]["evidence"][0]["source_url"] == "https://example.com/b"
    assert all(c["archived"] is False for c in claims)
