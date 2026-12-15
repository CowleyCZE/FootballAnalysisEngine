"""Testy časově vážených Dixon-Coles MLE ratingů (TODO Přesnost tipů - opponent_ratings)."""
import math

import pytest

from app.statistics.team_rating import compute_dc_mle_ratings
from app.statistics import score_predictor as sp


def _rows(strong_recent: bool) -> list:
    """Šestikolová miniliga (týmy 1–4); tým 1 dominuje buď nedávno, nebo dávno."""
    old = [
        {"home_team_id": 1, "away_team_id": 2, "home_goals": 4, "away_goals": 0, "scheduled_at": "2026-01-10T18:00:00+00:00"},
        {"home_team_id": 3, "away_team_id": 4, "home_goals": 1, "away_goals": 1, "scheduled_at": "2026-01-11T18:00:00+00:00"},
        {"home_team_id": 2, "away_team_id": 3, "home_goals": 2, "away_goals": 1, "scheduled_at": "2026-01-17T18:00:00+00:00"},
        {"home_team_id": 4, "away_team_id": 1, "home_goals": 0, "away_goals": 3, "scheduled_at": "2026-01-18T18:00:00+00:00"},
        {"home_team_id": 1, "away_team_id": 3, "home_goals": 0, "away_goals": 0, "scheduled_at": "2026-01-24T18:00:00+00:00"},
        {"home_team_id": 2, "away_team_id": 4, "home_goals": 1, "away_goals": 2, "scheduled_at": "2026-01-25T18:00:00+00:00"},
    ]
    recent = [
        {"home_team_id": 1, "away_team_id": 2, "home_goals": 0, "away_goals": 0, "scheduled_at": "2026-01-10T18:00:00+00:00"},
        {"home_team_id": 3, "away_team_id": 4, "home_goals": 1, "away_goals": 1, "scheduled_at": "2026-01-11T18:00:00+00:00"},
        {"home_team_id": 2, "away_team_id": 3, "home_goals": 2, "away_goals": 1, "scheduled_at": "2026-01-17T18:00:00+00:00"},
        {"home_team_id": 4, "away_team_id": 1, "home_goals": 0, "away_goals": 3, "scheduled_at": "2026-01-18T18:00:00+00:00"},
        {"home_team_id": 1, "away_team_id": 3, "home_goals": 4, "away_goals": 0, "scheduled_at": "2026-01-24T18:00:00+00:00"},
        {"home_team_id": 2, "away_team_id": 4, "home_goals": 1, "away_goals": 2, "scheduled_at": "2026-01-25T18:00:00+00:00"},
    ]
    return old if not strong_recent else recent


ROWS = [
    {"home_team_id": 1, "away_team_id": 2, "home_goals": 3, "away_goals": 0, "scheduled_at": "2026-10-01T18:00:00+00:00"},
    {"home_team_id": 2, "away_team_id": 3, "home_goals": 0, "away_goals": 2, "scheduled_at": "2026-10-05T18:00:00+00:00"},
    {"home_team_id": 3, "away_team_id": 1, "home_goals": 1, "away_goals": 1, "scheduled_at": "2026-10-08T18:00:00+00:00"},
    {"home_team_id": 1, "away_team_id": 3, "home_goals": 2, "away_goals": 1, "scheduled_at": "2026-10-12T18:00:00+00:00"},
    {"home_team_id": 2, "away_team_id": 1, "home_goals": 1, "away_goals": 4, "scheduled_at": "2026-10-15T18:00:00+00:00"},
    {"home_team_id": 3, "away_team_id": 2, "home_goals": 2, "away_goals": 2, "scheduled_at": "2026-10-18T18:00:00+00:00"},
]


def test_strong_attack_team_gets_higher_rating():
    ratings = compute_dc_mle_ratings(ROWS, 2.0)
    assert set(ratings) == {1, 2, 3}
    assert ratings[1][0] > ratings[2][0]  # tým 1 vstřelil nejvíc
    assert ratings[2][1] > ratings[1][1]  # tým 2 dostal nejvíc


def test_time_decay_prefers_recent_performance():
    old_strong = compute_dc_mle_ratings(_rows(False), 2.0)
    recent_strong = compute_dc_mle_ratings(_rows(True), 2.0)
    # Stejné výsledky, jiné časové pořadí: nedávná silná forma má vést k vyššímu útoku.
    assert recent_strong[1][0] > old_strong[1][0]


def test_time_decay_none_is_uniform_weights():
    no_decay = compute_dc_mle_ratings(ROWS, 2.0, time_decay_xi=0.0)
    shifted = [dict(r, scheduled_at="2026-10-18T18:00:00+00:00") for r in ROWS]
    # Se zcela vypnutým úbytkem nemá časové posunutí všech zápasů žádný vliv.
    assert compute_dc_mle_ratings(shifted, 2.0, time_decay_xi=0.0) == no_decay


def test_empty_and_invalid_inputs_return_empty():
    assert compute_dc_mle_ratings([], 2.0) == {}
    assert compute_dc_mle_ratings(ROWS, 0.0) == {}
    assert compute_dc_mle_ratings(ROWS, float("nan")) == {}
    assert compute_dc_mle_ratings([{"home_team_id": 1, "away_team_id": 2}], 2.0) == {}
    undated = [dict(r, scheduled_at=None) for r in ROWS]
    assert compute_dc_mle_ratings(undated, 2.0) == {}


def test_ratings_normalized_and_bounded():
    ratings = compute_dc_mle_ratings(ROWS, 2.0, rating_min=0.6, rating_max=1.6)
    gm = math.exp(sum(math.log(r[0]) for r in ratings.values()) / len(ratings))
    assert gm == pytest.approx(1.0, abs=1e-6)
    for atk, dfn in ratings.values():
        assert 0.6 <= atk <= 1.6
        assert 0.6 <= dfn <= 1.6


def test_predict_engine_switch_changes_prediction_and_default_is_unchanged():
    base = sp.ExactScorePredictor.predict(list(ROWS), 1, 3, league_rows=list(ROWS))
    assert base is not None
    try:
        sp.set_rating_engine("dc_mle")
        dc = sp.ExactScorePredictor.predict(list(ROWS), 1, 3, league_rows=list(ROWS))
        assert dc is not None
        assert (dc["expected_home_goals"], dc["expected_away_goals"]) != (
            base["expected_home_goals"], base["expected_away_goals"])
    finally:
        sp.reset_rating_engine()
    assert sp.get_rating_engine() == "heuristic"
    after = sp.ExactScorePredictor.predict(list(ROWS), 1, 3, league_rows=list(ROWS))
    assert (after["expected_home_goals"], after["expected_away_goals"]) == (
        base["expected_home_goals"], base["expected_away_goals"])


def test_predict_unknown_engine_raises_value_error():
    with pytest.raises(ValueError):
        sp.set_rating_engine("neexistujici")
