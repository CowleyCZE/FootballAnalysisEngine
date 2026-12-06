# -*- coding: utf-8 -*-
"""TODO bod 19 - oznaceni statisticke predikce podle stavu behu a researchu.

"Kompletni analyza" jen pri COMPLETED a splnenych povinnych research domenech;
UNRESOLVED / nedostatecna data musi byt explicitne oznaceny.
"""
import json
import sqlite3

from app.ai.context_builder import ContextBuilder


def _make_db(tmp_path, run_state=None, error_text=None, tasks=None, prior_only=False):
    db = tmp_path / "football.db"
    factors = {"tip_outcome": "home", "prior_only": prior_only, "modal_score": "1-1"}
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE match_predictions ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER, run_id TEXT, model_version TEXT,"
            "data_cutoff_at TEXT, expected_home_goals REAL, expected_away_goals REAL,"
            "predicted_home_goals INTEGER, predicted_away_goals INTEGER,"
            "home_win_probability REAL, draw_probability REAL, away_win_probability REAL,"
            "score_probabilities_json TEXT, sample_size INTEGER, factors_json TEXT)"
        )
        conn.execute(
            "INSERT INTO match_predictions (match_id, run_id, model_version, data_cutoff_at,"
            " expected_home_goals, expected_away_goals, predicted_home_goals, predicted_away_goals,"
            " home_win_probability, draw_probability, away_win_probability,"
            " score_probabilities_json, sample_size, factors_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (50, "run-1", "poisson-dc-context-v7", "2026-06-01T00:00:00Z",
             1.5, 1.1, 2, 1, 0.5, 0.25, 0.25, "{}", 12, json.dumps(factors)),
        )
        if run_state is not None:
            conn.execute("CREATE TABLE pipeline_runs (run_id TEXT, state TEXT, error_text TEXT)")
            conn.execute("INSERT INTO pipeline_runs VALUES (?, ?, ?)", ("run-1", run_state, error_text))
        if tasks is not None:
            conn.execute("CREATE TABLE research_tasks (run_id TEXT, status TEXT, required INTEGER)")
            conn.executemany("INSERT INTO research_tasks VALUES (?, ?, ?)",
                             [("run-1", status, int(required)) for status, required in tasks])
    return str(db)


def test_completed_run_with_fulfilled_required_research_is_complete(tmp_path):
    db = _make_db(tmp_path, run_state="COMPLETED",
                  tasks=[("SUCCESS", 1), ("SUCCESS", 1), ("NO_RESULT", 0)])
    loaded = ContextBuilder(db_path=db).load_prediction_from_db(50)
    assert loaded["analysis_label"] == "kompletn\u00ed anal\u00fdza"
    assert loaded["analysis_note"] is None
    assert loaded["run_state"] == "COMPLETED"
    assert loaded["research_state"]["required_fulfilled"] is True
    assert loaded["research_state"]["tasks_by_status"] == {"SUCCESS": 2, "NO_RESULT": 1}


def test_unresolved_run_is_marked_with_reason(tmp_path):
    db = _make_db(tmp_path, run_state="UNRESOLVED", error_text="coverage 0.6 < 0.8",
                  tasks=[("NO_RESULT", 1), ("SUCCESS", 1)])
    loaded = ContextBuilder(db_path=db).load_prediction_from_db(50)
    assert loaded["analysis_label"] == "predikce dokon\u010dena s omezen\u00fdm researchem"
    assert loaded["run_state"] == "UNRESOLVED"
    assert "coverage 0.6 < 0.8" in loaded["analysis_note"]
    assert loaded["research_state"]["required_fulfilled"] is False


def test_completed_run_with_missing_required_domain_is_limited(tmp_path):
    db = _make_db(tmp_path, run_state="COMPLETED", tasks=[("NO_RESULT", 1), ("SUCCESS", 0)])
    loaded = ContextBuilder(db_path=db).load_prediction_from_db(50)
    assert loaded["analysis_label"] == "predikce dokon\u010dena s omezen\u00fdm researchem"
    assert "povinn\u00e9 research dom\u00e9ny" in loaded["analysis_note"]


def test_prior_only_prediction_without_run_state_warns(tmp_path):
    db = _make_db(tmp_path, prior_only=True)
    loaded = ContextBuilder(db_path=db).load_prediction_from_db(50)
    assert loaded["run_state"] is None
    assert loaded["analysis_label"] == "predikce dokon\u010dena s omezen\u00fdm researchem"
    assert "prioru" in loaded["analysis_note"]


def test_same_result_from_db_as_api_payload(tmp_path):
    db = _make_db(tmp_path, run_state="UNRESOLVED", error_text="Research produced no usable result",
                  tasks=[("FAILED", 1)])
    builder = ContextBuilder(db_path=db)
    loaded = builder.load_prediction_from_db(50)
    direct = builder.load_run_research_state("run-1")
    assert loaded["research_state"] == direct
    assert loaded["run_state_reason"] == direct["run_state_reason"]
    assert loaded["analysis_note"] and "Research produced no usable result" in loaded["analysis_note"]
