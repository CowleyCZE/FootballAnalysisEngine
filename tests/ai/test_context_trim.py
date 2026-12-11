# -*- coding: utf-8 -*-
"""Trim limitu snapshotu v ContextBuilderu - na izolovane tmp databazi
(TODO bod 57, 12. 12. 2026; puvodne test visel na produkční database/football.db
a match_id 593, bez ni tise prochazel jako prazdny).
"""
import json
import sqlite3

from app.ai.context_builder import ContextBuilder
from app.database.schema import initialize_database


def _setup_db(tmp_path):
    db_path = str(tmp_path / "trim.db")
    initialize_database(db_path)
    big_profile = json.dumps({"strength": "x" * 5000, "notes": "y" * 5000})
    big_ctx = json.dumps({"summary": "z" * 3000, "facts": ["w" * 500]})
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO teams(id, name, normalized_name) VALUES (1, 'Sparta Praha', 'sparta praha'), "
            "(2, 'Slavia Praha', 'slavia praha')"
        )
        conn.execute(
            "INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at, status) "
            "VALUES (593, 'Chance Liga', 1, 2, '2026-11-10T18:00:00+00:00', 'RESOLVED')"
        )
        for team_id in (1, 2):
            conn.execute(
                "INSERT INTO team_profile_snapshots(team_id, data_cutoff_at, source_run_id, profile_json) "
                "VALUES (?, ?, ?, ?)",
                (team_id, "2026-11-01T00:00:00+00:00", "RUN-SEED", big_profile),
            )
        conn.execute(
            "INSERT INTO runs(run_id, status, started_at) VALUES ('RUN-SEED', 'COMPLETED', datetime('now'))"
        )
        conn.execute(
            "INSERT INTO runs(run_id, status, started_at) VALUES ('RUN-TRIM-1', 'COMPLETED', datetime('now'))"
        )
        conn.execute(
            "INSERT INTO match_context_snapshots(match_id, run_id, data_cutoff_at, context_json) "
            "VALUES (593, 'RUN-TRIM-1', ?, ?)",
            ("2026-11-01T00:00:00+00:00", big_ctx),
        )
        conn.commit()
    return db_path


def test_team_profile_trimmed(tmp_path):
    builder = ContextBuilder(db_path=_setup_db(tmp_path))
    profiles = builder.load_team_profiles({"match_id": 593}, max_chars=1000)
    assert profiles, "snapshots musi existovat"
    for side in ("home", "away"):
        assert len(str(profiles[side]["profile"])) <= 1000


def test_match_context_trimmed(tmp_path):
    builder = ContextBuilder(db_path=_setup_db(tmp_path))
    ctx = builder.load_match_context({"match_id": 593, "run_id": "RUN-TRIM-1"}, max_chars=500)
    assert ctx, "snapshot musi existovat"
    assert len(str(ctx)) <= 500
