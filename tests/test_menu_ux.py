# -*- coding: utf-8 -*-
"""UX vylepseni menu (TODO body 35, 55; 12. 12. 2026).

- short-poll po startu pipeline (_short_poll_run)
- hint, kdyz neni aktivni worker (_worker_hint_line)
"""
import pytest
import sqlite3
from datetime import datetime, timezone

import menu
from app.database.schema import initialize_database


@pytest.fixture
def setup_db(tmp_path, monkeypatch):
    db_path = str(tmp_path / "menu-ux.db")
    initialize_database(db_path)
    monkeypatch.setattr(menu, "DB_PATH", db_path)
    return db_path


def test_worker_hint_shown_without_active_worker(setup_db):
    db_path = setup_db
    hint = menu._worker_hint_line()
    assert "run_worker.py" in hint


def test_worker_hint_empty_with_active_worker(setup_db):
    db_path = setup_db
    with sqlite3.connect(db_path) as conn:
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO workers(worker_id, worker_type, status, last_heartbeat, registered_at) "
            "VALUES ('w1', 'research', 'BUSY', ?, ?)",
            (now_iso, now_iso),
        )
        conn.commit()
    hint = menu._worker_hint_line()
    assert hint == ""


def test_short_poll_reports_queue_and_exits_on_terminal(setup_db, monkeypatch, capsys):
    db_path = setup_db
    with sqlite3.connect(db_path) as conn:
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO pipeline_runs(run_id, match_id, state, cycle, max_cycles, data_cutoff_at, started_at, updated_at) "
            "VALUES ('RUN-UX-1', 1, 'DISCOVERY', 1, 3, ?, ?, ?)",
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO jobs(job_id, job_type, status, priority, run_id, max_attempts) "
            "VALUES ('j1', 'RESEARCH', 'SUCCESS', 50, 'RUN-UX-1', 3)"
        )
        conn.commit()
    # user potvrdi polling, zadne dalsi inputy nejsou potreba (joby jsou terminalni)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "")
    # zadne cekani: terminalni joby ukonci smycku po prvnim vypisu
    menu._short_poll_run("RUN-UX-1", duration_s=1, interval_s=0.1)
    out = capsys.readouterr().out
    assert "Fronta: SUCCESS: 1" in out


def test_short_poll_skipped_on_decline(setup_db, monkeypatch, capsys):
    setup_db
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")
    menu._short_poll_run("RUN-UX-2", duration_s=1)
    out = capsys.readouterr().out
    assert "Fronta" not in out
