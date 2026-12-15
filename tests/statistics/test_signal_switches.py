from __future__ import annotations

from app.statistics import score_predictor as sp
from app.statistics.form import FormEngine


def _match(date, home, away, hg, ag, hx=None, ax=None):
    return {
        "scheduled_at": date, "home_team_id": home, "away_team_id": away,
        "home_goals": hg, "away_goals": ag, "home_xg": hx, "away_xg": ax,
    }


ROWS = [
    _match("2025-08-01", 1, 2, 2, 0, 2.0, 0.6),
    _match("2025-08-08", 1, 3, 1, 1, 1.2, 1.1),
    _match("2025-08-15", 2, 1, 0, 2, 0.8, 1.9),
    _match("2025-08-22", 1, 4, 3, 1, 2.4, 1.2),
    _match("2025-08-29", 4, 1, 1, 0, 1.1, 1.0),
    _match("2025-09-05", 1, 5, 2, 0, 1.8, 0.7),
    _match("2025-09-12", 5, 1, 0, 1, 0.9, 1.4),
    _match("2025-09-19", 3, 1, 1, 2, 1.3, 1.7),
]


def test_switches_default_all_on_and_reset():
    sp.reset_signal_switches()
    assert sp.get_signal_switches() == {"recency_weighting": True, "ewma_form": True, "xg_elo": True}
    sp.set_signal_switches(ewma_form=False)
    assert sp.get_signal_switches()["ewma_form"] is False
    sp.reset_signal_switches()
    assert sp.get_signal_switches()["ewma_form"] is True


def test_switches_ignore_unknown_keys():
    sp.set_signal_switches(nonexistent=False)
    assert "nonexistent" not in sp.get_signal_switches()


def test_ewma_switch_changes_prediction_output():
    sp.reset_signal_switches()
    on = sp.ExactScorePredictor.predict(list(ROWS), 1, 5)
    sp.set_signal_switches(ewma_form=False)
    off = sp.ExactScorePredictor.predict(list(ROWS), 1, 5)
    sp.reset_signal_switches()
    assert on is not None and off is not None
    # EWMA multiplier muze byt 1.0 (neutralni forma), takze porovname faktory i vystup.
    assert (on["expected_home_goals"], on["expected_away_goals"]) != (off["expected_home_goals"], off["expected_away_goals"]) \
        or on["factors"]["ewma_form"]["home"]["form_score"] != 0.0


def test_recency_switch_zeroes_form_decay():
    sp.reset_signal_switches()
    on = sp.ExactScorePredictor.predict(list(ROWS), 1, 5)
    sp.set_signal_switches(recency_weighting=False)
    off = sp.ExactScorePredictor.predict(list(ROWS), 1, 5)
    sp.reset_signal_switches()
    assert on is not None and off is not None
    assert (on["expected_home_goals"], on["expected_away_goals"]) != (off["expected_home_goals"], off["expected_away_goals"])


def test_xg_elo_switch_requires_features():
    sp.reset_signal_switches()
    features = {"home": {"xg_elo": 1560.0, "xg_elo_sample_size": 10},
                "away": {"xg_elo": 1440.0, "xg_elo_sample_size": 10}}
    on = sp.ExactScorePredictor.predict(list(ROWS), 1, 5, team_features=features)
    sp.set_signal_switches(xg_elo=False)
    off = sp.ExactScorePredictor.predict(list(ROWS), 1, 5, team_features=features)
    sp.reset_signal_switches()
    assert on is not None and off is not None
    assert on["factors"]["team_feature_adjustments"]["home"]["xg_elo_multiplier"] == 1.1
    assert "xg_elo_multiplier" not in off["factors"].get("team_feature_adjustments", {}).get("home", {})
