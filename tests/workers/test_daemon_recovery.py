# -*- coding: utf-8 -*-
"""Worker daemon spouští recovery opuštěných jobů (běh 142, 11. 12. 2026).

Recovery dříve běžela jen v orchestrátorovém `tick()` — v nasazení jen s workery
(scripts/run_worker.py) zůstal CLAIMED job mrtvého workera uvíznutý navždy, i po
restartu workera. Daemon nyní recovery volá sám (start + periodicky).
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from app.jobs.store import JobStore
from app.workers.daemon import WorkerDaemon


def _daemon(tmp_path):
    db = str(tmp_path / "daemon.db")
    return WorkerDaemon(
        worker_id="worker-test",
        capabilities=["RESEARCH"],
        db_path=db,
        poll_interval=0.1,
    ), db


def test_daemon_runs_recovery_periodically(tmp_path, monkeypatch):
    daemon, _db = _daemon(tmp_path)
    calls = []
    monkeypatch.setattr(daemon.recovery, "recover_dead_workers_and_jobs", lambda: calls.append(1) or 0)
    daemon.maybe_recover()
    daemon.maybe_recover()  # interval gate: hned po sobě se nemá volat znovu
    assert len(calls) == 1
    daemon._last_recovery = 0.0
    daemon.maybe_recover()
    assert len(calls) == 2


def test_daemon_recovery_requeues_stale_claimed_job(tmp_path):
    daemon, db = _daemon(tmp_path)
    store = JobStore(db)
    store.create_job("research-stuck", "RESEARCH", 50, "run-1", {}, "fp-stuck", 80, 3)
    store.claim("worker-dead", ["RESEARCH"])
    stale = (datetime.now(timezone.utc) - timedelta(seconds=900)).isoformat()
    with store.connect() as conn:
        conn.execute("UPDATE jobs SET heartbeat_at=? WHERE job_id='research-stuck'", (stale,))

    daemon.maybe_recover()

    with sqlite3.connect(db) as conn:
        status = conn.execute("SELECT status FROM jobs WHERE job_id='research-stuck'").fetchone()[0]
    assert status in ("RETRY", "FAILED")  # podle attempts; job už není CLAIMED
