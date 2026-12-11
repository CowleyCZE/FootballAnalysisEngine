# -*- coding: utf-8 -*-
"""Lifecycle log JOB_DONE pro každý uzavřený job (TODO bod 53, 12. 12. 2026).

Dříve se o uzavření jobu nic nelogovalo - v dlouhém běhu nešlo dohledat,
proč job skončil ACCEPTED_NO_RESULT / FAILED / RETRY.
"""
import logging
import sqlite3

import pytest

from app.jobs.store import JobStore
from app.workers.daemon import WorkerDaemon


def _daemon(tmp_path):
    db = str(tmp_path / "daemon_log.db")
    daemon = WorkerDaemon(
        worker_id="worker-log",
        capabilities=["RESEARCH"],
        db_path=db,
        poll_interval=0.1,
    )
    return daemon, db


def _enqueue_research(db, job_id, payload):
    store = JobStore(db)
    store.create_job(job_id, "RESEARCH", 50, "run-1", payload, f"fp-{job_id}", 80, 3)


def test_job_done_logged_for_accepted_no_result(tmp_path, caplog):
    daemon, db = _daemon(tmp_path)
    _enqueue_research(db, "job-noresult", {"domain": "fotmob.com"})
    monkey_handler = lambda payload: {"status": "NO_RESULT", "reason_code": "EMPTY_SEARCH"}
    daemon.HANDLERS = {"RESEARCH": monkey_handler}

    with caplog.at_level(logging.INFO, logger="app.workers.daemon"):
        daemon.run_once()

    done = [r for r in caplog.records if "JOB_DONE" in r.getMessage()]
    assert len(done) == 1
    msg = done[0].getMessage()
    assert "db_status=SUCCESS" in msg
    assert "engine_status=NO_RESULT" in msg
    assert "reason=EMPTY_SEARCH" in msg
    assert "outcome=ACCEPTED_NO_RESULT" in msg
    with sqlite3.connect(db) as conn:
        status = conn.execute("SELECT status FROM jobs WHERE job_id='job-noresult'").fetchone()[0]
    assert status == "SUCCESS"


def test_job_done_logged_for_failed_reason(tmp_path, caplog):
    daemon, db = _daemon(tmp_path)
    _enqueue_research(db, "job-filtered", {"domain": "example.com", "required": True})
    daemon.HANDLERS = {"RESEARCH": lambda payload: {
        "status": "NO_RESULT", "reason_code": "FILTERED_OUT", "retriable": False,
    }}

    with caplog.at_level(logging.INFO, logger="app.workers.daemon"):
        daemon.run_once()

    done = [r for r in caplog.records if "JOB_DONE" in r.getMessage()]
    assert len(done) == 1
    msg = done[0].getMessage()
    assert "db_status=FAILED" in msg
    assert "reason=FILTERED_OUT" in msg
    with sqlite3.connect(db) as conn:
        status = conn.execute("SELECT status FROM jobs WHERE job_id='job-filtered'").fetchone()[0]
    assert status == "FAILED"
