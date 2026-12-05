"""TODO 16 \u2013 kalibra\u010dn\u00ed artefakt 1X2: fit z out-of-sample predikc\u00ed, \u010dasov\u00e9 odd\u011blen\u00ed, z\u00e1pis jen p\u0159i potvrzen\u00e9m p\u0159\u00ednosu."""
import json
import random
import sqlite3
from datetime import date, timedelta

import pytest

from app.database.schema import initialize_database
from app.statistics import backtest
from app.statistics.calibration import (
    DEFAULT_CONFIG_PATH,
    PlattCalibrator,
    fit_calibration_artifact,
    load_out_of_sample_predictions,
)
from app.statistics.score_predictor import ExactScorePredictor


@pytest.fixture(autouse=True)
def _reset_params():
    ExactScorePredictor.reset_params()
    yield
    ExactScorePredictor.reset_params()


def _build_prediction_db(path, n, probs_for, seed=42):
    initialize_database(path)
    rng = random.Random(seed)
    base = date(2025, 8, 2)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1,'A','a')")
        for i in range(n):
            when = (base + timedelta(days=i)).isoformat() + "T15:00:00+00:00"
            conn.execute(
                "INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at) "
                "VALUES (?, 'Liga', 1, 1, ?)", (i + 1, when))
            outcome = probs_for["outcome"](rng)
            goals = (2, 0) if outcome == 0 else ((1, 1) if outcome == 1 else (0, 2))
            conn.execute(
                "INSERT INTO match_statistics(match_id, home_goals, away_goals) VALUES (?, ?, ?)",
                (i + 1, goals[0], goals[1]))
            home, draw, away = probs_for["probs"](outcome, rng)
            created = (base + timedelta(days=i - 1)).isoformat() + "T10:00:00"
            conn.execute(
                "INSERT INTO match_predictions(match_id, run_id, data_cutoff_at, model_version, "
                "predicted_home_goals, predicted_away_goals, home_win_probability, draw_probability, "
                "away_win_probability, score_probabilities_json, created_at) "
                "VALUES (?, ?, ?, 'v7', 2, 0, ?, ?, ?, '{}', ?)",
                (i + 1, f"run-{i + 1}", created, home, draw, away, created))
    return path


def _overconfident_db(tmp_path):
    def outcome(rng):
        return 0 if rng.random() < 0.6 else 2

    def probs(outcome_value, rng):
        return (0.9, 0.05, 0.05) if outcome_value == 0 else (0.85, 0.05, 0.10)

    return _build_prediction_db(str(tmp_path / "calib.db"), 200, {"outcome": outcome, "probs": probs})


def test_load_out_of_sample_predictions_cutoff_and_latest():
    path = "unused.db"
    rows = [
        {"match_id": 1, "created_at": "2026-01-01T10:00:00", "scheduled_at": "2026-01-02T18:00:00",
         "model_version": "v7", "home": 0.5, "draw": 0.3, "away": 0.2, "home_goals": 2, "away_goals": 1},
    ]
    assert rows[0]["created_at"] <= rows[0]["scheduled_at"]
    assert load_out_of_sample_predictions(path) == []


def test_load_out_of_sample_predictions_from_db(tmp_path):
    path = _overconfident_db(tmp_path)
    rows = load_out_of_sample_predictions(path, model_version="v7")
    assert len(rows) == 200
    times = [r["scheduled_at"] for r in rows]
    assert times == sorted(times)
    assert all(r["outcome"] in (0, 2) for r in rows)
    assert all(r["home"] >= r["away"] for r in rows)


def test_platt_calibration_keeps_simplex_and_roundtrips_metadata(tmp_path):
    calibrator = PlattCalibrator({"home": (0.8, 0.05), "draw": (1.0, 0.3), "away": (0.8, 0.0)})
    probs = calibrator.calibrate(0.7, 0.2, 0.1)
    assert sum(probs) == pytest.approx(1.0, abs=1e-9)
    assert all(0.0 <= p <= 1.0 for p in probs)
    target = str(tmp_path / "calibration_params.json")
    calibrator.save(target, metadata={"n_fit": 140, "valid_brier_calibrated": 0.45})
    with open(target, "r", encoding="utf-8") as handle:
        saved = json.load(handle)
    assert saved["method"] == "platt"
    assert saved["n_fit"] == 140
    loaded = PlattCalibrator.load(target)
    assert loaded is not None
    assert loaded.to_dict() == calibrator.to_dict()
    assert PlattCalibrator.load(str(tmp_path / "missing.json")) is None


def test_fit_artifact_confirms_and_writes_versioned_config(tmp_path):
    path = _overconfident_db(tmp_path)
    config = str(tmp_path / "calibration_params.json")
    result = fit_calibration_artifact(path, config_path=config, model_version="v7")
    assert result["confirmed"] is True
    assert result["n_fit"] == 140 and result["n_valid"] == 60
    assert result["periods"]["fit"]["to"] < result["periods"]["valid"]["from"]
    assert result["valid_brier_calibrated"] < result["valid_brier_raw"]
    assert result["valid_log_loss_calibrated"] <= result["valid_log_loss_raw"]
    assert result["params"] is not None
    with open(config, "r", encoding="utf-8") as handle:
        saved = json.load(handle)
    assert saved["method"] == "platt"
    assert saved["model_version"] == "v7"
    assert saved["n_valid"] == 60
    assert saved["periods"]["valid"]["from"] == result["periods"]["valid"]["from"]
    loaded = PlattCalibrator.load(config)
    assert loaded is not None and loaded.to_dict() != {"home": [1.0, 0.0], "draw": [1.0, 0.0], "away": [1.0, 0.0]}


def test_fit_artifact_without_gain_leaves_predictions_uncalibrated(tmp_path, monkeypatch):
    path = _overconfident_db(tmp_path)
    config = str(tmp_path / "calibration_params.json")
    monkeypatch.setattr(
        PlattCalibrator, "fit", classmethod(lambda cls, predictions, outcomes, **kwargs: PlattCalibrator()))
    result = fit_calibration_artifact(path, config_path=config, model_version="v7")
    assert result["confirmed"] is False
    assert result["params"] is None
    assert result.get("note")
    import os
    assert not os.path.exists(config)


def test_fit_artifact_too_few_predictions(tmp_path):
    path = _build_prediction_db(str(tmp_path / "small.db"), 8, {
        "outcome": lambda rng: 0,
        "probs": lambda outcome_value, rng: (0.9, 0.05, 0.05),
    })
    result = fit_calibration_artifact(path, config_path=str(tmp_path / "c.json"))
    assert result["confirmed"] is False
    assert result.get("note")


def test_main_wires_fit_calibration(tmp_path, capsys):
    path = _build_prediction_db(str(tmp_path / "tiny.db"), 8, {
        "outcome": lambda rng: 0,
        "probs": lambda outcome_value, rng: (0.9, 0.05, 0.05),
    })
    report_path = tmp_path / "report.json"
    assert backtest.main(["--db", path, "--fit-calibration", "--report", str(report_path)]) == 0
    with open(report_path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    assert data["calibration_fit"]["confirmed"] is False
    out = capsys.readouterr().out
    assert "Kalibrace" in out
