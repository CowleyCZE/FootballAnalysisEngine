"""TODO bod 11 - validace vah michani golu a xG.

Vaha se vybere pouze podle validacni casti; zaverecny test muze byt jinak
preferovany, ale nikdy nesmi o volbe rozhodnout (test_untouched).
"""
import pytest

from app.statistics import backtest
from app.statistics.score_predictor import ExactScorePredictor


def _items(n, brier, outcome=0):
    return [
        {
            "outcome": outcome, "correct": 1.0, "brier": brier, "log_loss": 0.6,
            "exact": 0.0, "goals_abs_error": 1.0, "match_id": i,
            "scheduled_at": "2026-01-01T12:00:00Z", "season": "2025/26",
            "probs": [0.5, 0.25, 0.25],
        }
        for i in range(n)
    ]


def _rows():
    rows = []
    for i in range(8):
        home = 1 if i % 2 == 0 else 2
        away = 2 if i % 2 == 0 else 1
        rows.append({
            "match_id": 100 + i, "home_team_id": home, "away_team_id": away,
            "scheduled_at": f"2026-0{(i % 8) + 1}-01T12:00:00Z",
            "home_goals": 2 if home == 1 else 1, "away_goals": 1,
            "home_xg": 2.0 if home == 1 else 1.0, "away_xg": 1.0,
            "home_xga": 1.0, "away_xga": 2.0 if home == 1 else 1.0,
        })
    return rows


def test_xg_only_weight_is_within_tunable_bounds():
    assert ExactScorePredictor.TUNABLE_BOUNDS["XG_WEIGHT"][1] >= 1.0
    resolved, tuned = ExactScorePredictor._resolve_params({"XG_WEIGHT": 1.0})
    assert resolved["XG_WEIGHT"] == 1.0
    assert tuned["XG_WEIGHT"] == 1.0


def test_variants_cover_goals_only_blend_and_xg_only():
    variants = backtest.default_xg_weight_variants()
    assert variants["goals_only"] == 0.0
    assert variants["xg_only"] == 1.0
    assert variants["current_blend"] == ExactScorePredictor._DEFAULT_PARAMS["XG_WEIGHT"]
    assert len(set(variants.values())) == len(variants)


def _patch_periods(monkeypatch, dev, valid, test, briers):
    monkeypatch.setattr(backtest, "time_split", lambda inputs, d=0.56, v=0.14: (dev, valid, test))

    def fake_score_inputs(inputs, params=None):
        weight = (params or {}).get("XG_WEIGHT", 0.35)
        tag = inputs[0]["period"] if inputs else "dev"
        return _items(len(inputs), briers[tag][weight])

    monkeypatch.setattr(backtest, "_score_inputs", fake_score_inputs)


def test_selection_uses_validation_not_test(monkeypatch):
    dev = [{"period": "dev"}] * 56
    valid = [{"period": "valid"}] * 40
    test = [{"period": "test"}] * 30
    briers = {
        "dev": {0.0: 0.5, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
        "valid": {0.0: 0.20, 0.35: 0.50, 0.5: 0.55, 1.0: 0.60},
        "test": {0.0: 0.90, 0.35: 0.15, 0.5: 0.15, 1.0: 0.15},
    }
    _patch_periods(monkeypatch, dev, valid, test, briers)
    result = backtest.validate_xg_weight([])
    assert result["selected"] == "goals_only"
    assert result["selected_xg_weight"] == 0.0
    assert result["recommended"] is True
    assert result["test_untouched"] is True
    assert result["valid_brier_gain_vs_current"] == pytest.approx(0.30)
    assert result["variants"]["goals_only"]["test"]["brier"] == 0.9


def test_small_gain_keeps_current_weight(monkeypatch):
    dev = [{"period": "dev"}] * 56
    valid = [{"period": "valid"}] * 40
    test = [{"period": "test"}] * 30
    briers = {
        "dev": {0.0: 0.5, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
        "valid": {0.0: 0.400, 0.35: 0.400, 0.5: 0.402, 1.0: 0.405},
        "test": {0.0: 0.1, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
    }
    _patch_periods(monkeypatch, dev, valid, test, briers)
    result = backtest.validate_xg_weight([])
    assert result["selected"] == "current_blend"
    assert result["recommended"] is False
    assert "z\u016fst\u00e1v\u00e1" in result["note"]


def test_small_validation_sample_is_not_recommended(monkeypatch):
    dev = [{"period": "dev"}] * 20
    valid = [{"period": "valid"}] * 10
    test = [{"period": "test"}] * 5
    briers = {
        "dev": {0.0: 0.5, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
        "valid": {0.0: 0.10, 0.35: 0.50, 0.5: 0.55, 1.0: 0.60},
        "test": {0.0: 0.5, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
    }
    _patch_periods(monkeypatch, dev, valid, test, briers)
    result = backtest.validate_xg_weight([])
    assert result["selected"] == "goals_only"
    assert result["recommended"] is False
    assert result["n_valid"] < backtest.MIN_HOLDOUT


def test_report_contains_metrics_calibration_and_sample_size(monkeypatch):
    dev = [{"period": "dev"}] * 56
    valid = [{"period": "valid"}] * 40
    test = [{"period": "test"}] * 30
    briers = {
        "dev": {0.0: 0.5, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
        "valid": {0.0: 0.20, 0.35: 0.50, 0.5: 0.55, 1.0: 0.60},
        "test": {0.0: 0.5, 0.35: 0.5, 0.5: 0.5, 1.0: 0.5},
    }
    _patch_periods(monkeypatch, dev, valid, test, briers)
    result = backtest.validate_xg_weight([])
    for name, data in result["variants"].items():
        for period in ("dev", "valid", "test"):
            assert data[period]["n"] > 0, (name, period)
            assert "brier" in data[period] and "log_loss" in data[period]
        assert data["calibration_valid"], name
        assert data["xg_weight"] == data["xg_weight"]


def test_identical_goal_and_xg_series_prefer_current_blend():
    inputs = [
        {
            "match_id": 1000 + i,
            "home_team_id": 1 if i % 2 == 0 else 2,
            "away_team_id": 2 if i % 2 == 0 else 1,
            "scheduled_at": f"2026-0{(i % 9) + 1}-01T12:00:00Z",
            "home_goals": 2 if i % 2 == 0 else 1, "away_goals": 1,
            "rows": _rows(),
            "h2h_rows": [], "league_stats": None, "league_rows": None,
        }
        for i in range(40)
    ]
    result = backtest.validate_xg_weight(inputs)
    assert result["n_total"] == 40
    assert result["selected"] == "current_blend"
    assert result["test_untouched"] is True
    assert result["recommended"] is False
