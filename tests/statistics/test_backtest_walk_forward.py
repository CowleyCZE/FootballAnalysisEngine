"""TODO 14 \u2013 walk-forward backtest: \u010dasov\u00e9 splity, baseline, kalibrace, nejistota, reprodukovatelnost."""
import json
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


@pytest.fixture
def seasons_db(tmp_path):
    path = str(tmp_path / "walk.db")
    initialize_database(path)
    pairs = [(1, 2), (2, 3), (3, 1), (1, 3), (3, 2), (2, 1)]
    goals = [(2, 0), (1, 1), (0, 3), (3, 1), (2, 2), (0, 1)]
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO teams(id, name, normalized_name) VALUES (1,'A','a'),(2,'B','b'),(3,'C','c')")
        conn.execute("INSERT INTO competitions(id, name, country) VALUES (1,'Liga','CZ')")
        mid = 1
        for season, start in (("2025", date(2025, 7, 5)), ("2026", date(2026, 7, 4))):
            for i in range(18):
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


def _inputs(n):
    return [
        {"match_id": i, "scheduled_at": f"2026-01-{i:02d}T15:00:00+00:00", "season": "2026"}
        for i in range(1, n + 1)
    ]


def test_time_split_orders_and_disjoint():
    dev, valid, test = backtest.time_split(_inputs(10), 0.5, 0.3)
    assert (len(dev), len(valid), len(test)) == (5, 3, 2)
    all_ids = [i["match_id"] for i in dev + valid + test]
    assert sorted(all_ids) == list(range(1, 11))
    assert max(str(i["scheduled_at"]) for i in dev) <= min(str(i["scheduled_at"]) for i in valid)
    assert max(str(i["scheduled_at"]) for i in valid) <= min(str(i["scheduled_at"]) for i in test)


def test_expanding_baseline_starts_uniform():
    items = [{"outcome": k % 3} for k in range(4)]
    scored = backtest.expanding_baseline_scores(items)
    assert scored[0]["probs"] == [pytest.approx(1 / 3)] * 3
    assert scored[0]["brier"] == pytest.approx(2 / 3)
    assert scored[1]["probs"][0] == pytest.approx(1.0)
    summary = backtest.summarize_baseline(scored)
    assert summary["n"] == 4
    assert 0.0 <= summary["brier"] <= 2.0
    assert 0.0 <= summary["log_loss"] <= 20.0


def test_calibration_curve_structure():
    items = [
        {"outcome": 0, "probs": [0.65, 0.2, 0.15]},
        {"outcome": 0, "probs": [0.55, 0.25, 0.2]},
        {"outcome": 2, "probs": [0.2, 0.3, 0.5]},
        {"outcome": 1, "probs": [0.3, 0.45, 0.25]},
    ]
    curves = backtest.calibration_curve(items, n_bins=10)
    assert set(curves) == {"home", "draw", "away"}
    for label, bins in curves.items():
        for b in bins:
            assert b["n"] > 0
            assert 0.0 <= b["mean_predicted"] <= 1.0
            assert 0.0 <= b["empirical_rate"] <= 1.0
            assert b["bin"] == int(b["mean_predicted"] * 10) or b["bin"] == 9
    home_bins = [b["bin"] for b in curves["home"]]
    assert home_bins == sorted(home_bins)


def test_bootstrap_ci_reproducible_and_contains_point():
    items = [
        {"outcome": 0, "correct": 1.0, "brier": 0.4, "log_loss": 0.6},
        {"outcome": 1, "correct": 0.0, "brier": 0.8, "log_loss": 1.4},
        {"outcome": 2, "correct": 1.0, "brier": 0.3, "log_loss": 0.5},
    ]
    first = backtest.bootstrap_ci(items, n_bootstrap=200, seed=7)
    second = backtest.bootstrap_ci(items, n_bootstrap=200, seed=7)
    assert first == second
    point_brier = sum(i["brier"] for i in items) / 3
    assert first["brier_ci95"][0] <= point_brier <= first["brier_ci95"][1]
    assert first["brier_ci95"][0] <= first["brier_ci95"][1]


def test_season_loaded_in_inputs(seasons_db):
    inputs = backtest.build_inputs(seasons_db, "Liga", min_history=3)
    assert inputs, "backtest musi mit co vyhodnotit"
    seasons = {i.get("season") for i in inputs}
    assert seasons == {"2025", "2026"}


def test_walk_forward_report_structure(seasons_db):
    report = backtest.walk_forward_report(seasons_db, "Liga", min_history=3, n_bootstrap=100)
    assert report["n_total"] == report["n_dev"] + report["n_valid"] + report["n_test"]
    assert report["n_test"] > 0 and report["n_dev"] > 0
    assert report["periods"]["test"]["from"] >= report["periods"]["valid"]["to"]
    assert report["periods"]["test"]["to"] >= report["periods"]["test"]["from"]
    model_test = report["model"]["test"]
    assert model_test["n"] == report["n_test"]
    assert 0.0 <= model_test["accuracy_1x2"] <= 1.0
    assert 0.0 <= model_test["brier"] <= 2.0
    baseline = report["baseline_expanding_league"]
    assert baseline["n"] == report["n_test"]
    assert set(report["calibration_test"]) == {"home", "draw", "away"}
    assert report["uncertainty_test"]["seed"] == 20260101
    assert set(report["per_season"]) == {"2025", "2026"}
    assert report["odds_baseline"]["available"] is False
    assert report["odds_baseline"].get("note")


def test_walk_forward_report_reproducible(seasons_db):
    first = backtest.walk_forward_report(seasons_db, "Liga", min_history=3, n_bootstrap=100, seed=123)
    second = backtest.walk_forward_report(seasons_db, "Liga", min_history=3, n_bootstrap=100, seed=123)
    assert first == second


def test_walk_forward_report_with_tuned_params(seasons_db, tmp_path):
    config = tmp_path / "model_params.yaml"
    with open(config, "w", encoding="utf-8") as handle:
        yaml.safe_dump({"params": {"DC_RHO": -0.05}}, handle)
    report = backtest.walk_forward_report(
        seasons_db, "Liga", min_history=3, n_bootstrap=50, config_path=str(config))
    assert "tuned_test" in report
    assert report["tuned_test"]["n"] == report["n_test"]
    default = backtest.walk_forward_report(
        seasons_db, "Liga", min_history=3, n_bootstrap=50,
        config_path=str(tmp_path / "neexistuje.yaml"))
    assert "tuned_test" not in default


def test_main_includes_walk_forward_in_report(seasons_db, tmp_path, capsys):
    report_path = tmp_path / "backtest_report.json"
    assert backtest.main(["--db", seasons_db, "--min-history", "3", "--report", str(report_path)]) == 0
    with open(report_path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    wf = data["walk_forward"]
    assert wf["n_test"] > 0
    assert wf["periods"]["test"]["from"] and wf["periods"]["test"]["to"]
    out = capsys.readouterr().out
    assert "Walk-forward test" in out
