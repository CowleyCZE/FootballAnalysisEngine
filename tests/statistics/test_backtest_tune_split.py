"""TODO 15 \u2013 \u010dasov\u011b odd\u011blen\u00e9 lad\u011bn\u00ed: v\u00fdvoj/validace/nedot\u010den\u00fd test, z\u00e1pis configu jen p\u0159i potvrzen\u00e9m zlep\u0161en\u00ed."""
import sqlite3
from datetime import date, timedelta

import pytest
import yaml

from app.database.schema import initialize_database
from app.statistics import backtest
from app.statistics.score_predictor import ExactScorePredictor


@pytest.fixture(autouse=True)
def _reset_params():
    ExactScorePredictor.reset_params()
    yield
    ExactScorePredictor.reset_params()


def _inputs(n):
    return [
        {"match_id": i, "scheduled_at": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}T12:00:00"}
        for i in range(1, n + 1)
    ]


@pytest.fixture
def seasons_db(tmp_path):
    path = str(tmp_path / "tune.db")
    initialize_database(path)
    pairs = [(1, 2), (2, 3), (3, 1), (1, 3), (3, 2), (2, 1)]
    goals = [(2, 0), (1, 1), (0, 3), (3, 1), (2, 2), (0, 1)]
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1,'A','a'),(2,'B','b'),(3,'C','c')")
        conn.execute("INSERT INTO competitions(id, name, country) VALUES (1,'Liga','CZ')")
        mid = 1
        for season, start in (("2025", date(2025, 7, 5)), ("2026", date(2026, 7, 4))):
            for i in range(30):
                home, away = pairs[i % len(pairs)]
                hg, ag = goals[i % len(goals)]
                when = (start + timedelta(days=7 * i)).isoformat() + "T15:00:00+00:00"
                conn.execute(
                    "INSERT INTO matches(id, competition, competition_id, home_team_id, away_team_id, scheduled_at, season) "
                    "VALUES (?, 'Liga', 1, ?, ?, ?, ?)", (mid, home, away, when, season))
                conn.execute(
                    "INSERT INTO match_statistics(match_id, home_goals, away_goals) VALUES (?, ?, ?)", (mid, hg, ag))
                mid += 1
    return path


def test_tune_periods_ordered_and_disjoint(monkeypatch):
    monkeypatch.setattr(backtest, "evaluate", lambda items, params=None: {"brier": 0.6, "n": len(items)})
    result = backtest.tune(_inputs(300), grid={"DC_RHO": (-0.08, 0.0)})
    periods = result["periods"]
    assert periods["train"]["to"] < periods["valid"]["from"]
    assert periods["valid"]["to"] < periods["test"]["from"]
    assert result["n_train"] + result["n_valid"] + result["n_holdout"] == 300
    assert result["n_holdout"] > 0 and result["n_valid"] > 0
    assert result["test_untouched"] is True
    assert result["grid"] == {"DC_RHO": [-0.08, 0.0]}
    assert result["split_fractions"] == {"train": backtest.TRAIN_FRACTION, "valid": backtest.VALID_FRACTION}


def test_tune_gate_uses_validation_not_test(monkeypatch):
    inputs = _inputs(300)
    valid_end = int(len(inputs) * (backtest.TRAIN_FRACTION + backtest.VALID_FRACTION))
    test_from = inputs[valid_end]["scheduled_at"]
    train_to = inputs[int(len(inputs) * backtest.TRAIN_FRACTION) - 1]["scheduled_at"]

    def fake(items, params=None):
        rho = (params or {}).get("DC_RHO") if params else None
        if items and all(i["scheduled_at"] >= test_from for i in items):
            return {"brier": 0.4 if rho == 0.0 else 0.6, "n": len(items)}
        if items and all(i["scheduled_at"] <= train_to for i in items) and rho == 0.0:
            return {"brier": 0.59, "n": len(items)}
        return {"brier": 0.6, "n": len(items)}

    monkeypatch.setattr(backtest, "evaluate", fake)
    result = backtest.tune(inputs, grid={"DC_RHO": (-0.08, 0.0)})
    assert result["best_params"] == {"DC_RHO": 0.0}
    assert result["default_valid"]["brier"] == 0.6
    assert result["tuned_valid"]["brier"] == 0.6
    assert result["recommended"] is False
    assert result["tuned_test"]["brier"] == 0.4


def test_write_config_only_after_validation_confirms(monkeypatch, tmp_path):
    path = str(tmp_path / "model_params.yaml")
    tuning = {
        "recommended": True, "best_params": {"DC_RHO": 0.0},
        "n_train": 168, "n_valid": 42, "n_holdout": 90, "n_total": 300,
        "default_valid": {"brier": 0.6}, "tuned_valid": {"brier": 0.55},
        "periods": {"train": {"n": 168, "from": "a", "to": "b"},
                    "valid": {"n": 42, "from": "b", "to": "c"},
                    "test": {"n": 90, "from": "c", "to": "d"}},
        "grid": {"DC_RHO": [-0.08, 0.0]},
    }
    assert backtest.write_config(path, tuning, "Liga") is True
    with open(path, "r", encoding="utf-8") as handle:
        saved = yaml.safe_load(handle)
    assert saved["params"] == {"DC_RHO": 0.0}
    assert saved["n_total"] == 300
    assert saved["valid_brier_tuned"] == 0.55
    assert saved["periods"]["valid"]["from"] == "b"
    assert saved["grid"] == {"DC_RHO": [-0.08, 0.0]}
    assert backtest.write_config(path, {"recommended": False, "best_params": None}, "Liga") is False


def test_tune_on_real_predictions_splits_chronologically(seasons_db):
    inputs = backtest.build_inputs(seasons_db, "Liga", min_history=3)
    assert len(inputs) >= 30
    result = backtest.tune(inputs, grid={"DC_RHO": (-0.08, 0.0)})
    periods = result["periods"]
    assert periods["train"]["to"] < periods["valid"]["from"]
    assert periods["valid"]["to"] < periods["test"]["from"]
    assert result["n_train"] + result["n_valid"] + result["n_holdout"] == len(inputs)
    assert result["n_train"] >= 20
    assert result["tuned_test"]["n"] == result["n_holdout"]
    assert result["default_test"]["n"] == result["n_holdout"]


def test_retune_hint_prefers_n_total(tmp_path):
    cfg = tmp_path / "model_params.yaml"
    with open(cfg, "w", encoding="utf-8") as handle:
        yaml.safe_dump({"n_train": 369, "n_valid": 87, "n_holdout": 153, "n_total": 609, "params": {}}, handle)
    hint = backtest.retune_hint(609, str(cfg))
    assert hint["tuned_on"] == 609 and hint["new_matches"] == 0
    hint2 = backtest.retune_hint(660, str(cfg))
    assert hint2["new_matches"] == 51 and hint2["recommended"] is True
