# -*- coding: utf-8 -*-
"""TODO bod 12 - vzorek, pokryti xG, prior-only a nejistota ve vystupu predikce.

Testy overi nulovy, maly a plny vzorek; stejne faktory musi byt v predict()
vystupu, ve factors (ulozene predikce) i v load_prediction_from_db.
"""
import json
import sqlite3

from app.ai.context_builder import ContextBuilder
from app.statistics.score_predictor import ExactScorePredictor


def _row(i, home, away, with_xg=True):
    row = {
        "match_id": 100 + i, "home_team_id": home, "away_team_id": away,
        "scheduled_at": f"2026-{(i % 12) + 1:02d}-01T12:00:00Z",
        "home_goals": 2 if i % 3 else 1, "away_goals": 1,
    }
    if with_xg:
        row.update({
            "home_xg": 1.8 if i % 3 else 0.9, "away_xg": 1.0,
            "home_xga": 1.0, "away_xga": 1.4,
        })
    return row


def _rows_for_teams(n_per_team=8, with_xg=True):
    rows = []
    for i in range(n_per_team):
        if i % 2 == 0:
            rows.append(_row(i, 1, 9, with_xg))
            rows.append(_row(i + 100, 2, 8, with_xg))
        else:
            rows.append(_row(i, 9, 1, with_xg))
            rows.append(_row(i + 100, 8, 2, with_xg))
    return rows


def _predict(rows, **kwargs):
    pred = ExactScorePredictor.predict(
        rows, 1, 2, h2h_rows=kwargs.get("h2h_rows"),
        league_rows=kwargs.get("league_rows"),
        league_stats=kwargs.get("league_stats"),
    )
    assert pred is not None
    return pred


def test_zero_sample_is_prior_only_with_low_confidence():
    pred = _predict([_row(i, 7, 8) for i in range(6)])
    basis = pred["data_basis"]
    assert basis["prior_only"] is True
    assert basis["sample"]["min_matches"] == 0
    assert basis["sample"]["level"] == "none"
    assert basis["confidence"] == "low"
    assert "xg_history" in basis["missing_metrics"]
    assert basis["sample"]["period_from"] is None
    assert pred["uncertainty"]["note"] and "N\u00edzk\u00fd vzorek" in pred["uncertainty"]["note"]


def test_small_sample_marked_small_without_xg():
    pred = _predict(_rows_for_teams(3, with_xg=False))
    basis = pred["data_basis"]
    assert basis["prior_only"] is False
    assert basis["sample"]["min_matches"] == 3
    assert basis["sample"]["level"] == "small"
    assert "xg_history" in basis["missing_metrics"]
    assert basis["xg_coverage"]["sufficient_for_blend"] is False
    assert basis["confidence"] in ("medium", "low")


def test_full_sample_adequate_and_missing_metrics_empty():
    rows = _rows_for_teams(10)
    pred = _predict(rows, h2h_rows=[_row(200, 1, 2), _row(201, 2, 1)], league_rows=rows)
    basis = pred["data_basis"]
    assert basis["sample"]["min_matches"] >= 8
    assert basis["sample"]["level"] == "adequate"
    assert basis["sample"]["period_from"] and basis["sample"]["period_to"]
    assert basis["xg_coverage"]["home_matches_with_xg"] > 0
    assert basis["xg_coverage"]["sufficient_for_blend"] is True
    assert basis["missing_metrics"] == []
    assert basis["confidence"] == "high"
    assert pred["uncertainty"]["note"] is None


def test_uncertainty_interval_contains_expected_goals():
    rows = _rows_for_teams(10)
    pred = _predict(rows, h2h_rows=[_row(200, 1, 2)], league_rows=rows)
    interval = pred["uncertainty"]["goals_interval_80"]
    assert 0 <= interval["home"][0] <= round(pred["expected_home_goals"]) <= interval["home"][1] <= ExactScorePredictor.MAX_GOALS
    assert 0 <= interval["away"][0] <= round(pred["expected_away_goals"]) <= interval["away"][1] <= ExactScorePredictor.MAX_GOALS
    assert pred["uncertainty"]["top_score_probability"] == pred["predicted_score_probability"]
    assert pred["uncertainty"]["outcome_probability_margin"] >= 0


def test_data_basis_and_uncertainty_persisted_in_factors():
    pred = _predict(_rows_for_teams(3))
    assert pred["factors"]["data_basis"] == pred["data_basis"]
    assert pred["factors"]["uncertainty"] == pred["uncertainty"]


def test_load_prediction_from_db_surfaces_data_basis_and_uncertainty(tmp_path):
    pred = _predict(_rows_for_teams(3))
    db = tmp_path / "football.db"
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
            (
                50, "run-x", pred["model_version"], "2026-06-01T00:00:00Z",
                pred["expected_home_goals"], pred["expected_away_goals"],
                pred["predicted_home_goals"], pred["predicted_away_goals"],
                pred["home_win_probability"], pred["draw_probability"], pred["away_win_probability"],
                json.dumps(pred["score_probabilities"]), pred["sample_size"],
                json.dumps(pred["factors"]),
            ),
        )
    loaded = ContextBuilder(db_path=str(db)).load_prediction_from_db(50)
    assert loaded, "prediction not loaded"
    assert loaded["data_cutoff_at"] == "2026-06-01T00:00:00Z"
    assert loaded["data_basis"] == pred["data_basis"]
    assert loaded["uncertainty"] == pred["uncertainty"]
    assert loaded["data_basis"]["sample"]["level"] == "small"
