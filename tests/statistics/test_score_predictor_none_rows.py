"""Neodehrané zápasy (goals i xG jsou None) nesmí shodit predikci skóre."""
from app.statistics.score_predictor import ExactScorePredictor


def _row(match_id, home_id, away_id, hg, ag, hxg, axg, scheduled="2026-11-01T17:00:00+00:00"):
    return {
        "match_id": match_id,
        "home_team_id": home_id,
        "away_team_id": away_id,
        "home_goals": hg,
        "away_goals": ag,
        "home_xg": hxg,
        "away_xg": axg,
        "home_xga": None if hxg is None else 1.0,
        "away_xga": None if axg is None else 1.0,
        "scheduled_at": scheduled,
    }


H, A = 1, 2


def test_team_value_returns_none_for_unplayed_row():
    row = _row(1, H, A, None, None, None, None)
    assert ExactScorePredictor._team_value(row, H) is None


def test_team_rates_skip_unplayed_rows():
    played = [_row(i, H, A, 2, 1, 1.8, 1.1, scheduled=f"2026-10-{10 + i}T17:00:00+00:00") for i in range(1, 5)]
    unplayed = _row(99, H, A, None, None, None, None, scheduled="2026-11-20T17:00:00+00:00")
    rates = ExactScorePredictor._team_rates(played + [unplayed], H, "home")
    assert rates is not None
    attack, defence, n, split_used = rates
    assert n == 4
    assert attack > 0 and defence > 0
    assert split_used is True


def test_team_rates_none_when_only_unplayed_rows():
    unplayed = [_row(i, H, A, None, None, None, None) for i in range(1, 4)]
    assert ExactScorePredictor._team_rates(unplayed, H, "home") is None


def test_predict_survives_unplayed_rows_in_history():
    played = [_row(i, H, A, 2, 1, 1.8, 1.1, scheduled=f"2026-10-{10 + i}T17:00:00+00:00") for i in range(1, 5)]
    unplayed_home = _row(99, H, A, None, None, None, None, scheduled="2026-11-20T17:00:00+00:00")
    unplayed_away = _row(98, A, 3, None, None, None, None, scheduled="2026-11-20T17:00:00+00:00")
    result = ExactScorePredictor.predict(
        played + [unplayed_home, unplayed_away],
        H,
        A,
        league_rows=played,
    )
    assert result is not None
    # Pravdepodobnosti se zaokrouhluji na 6 desetinnych mist -> soucet muze byt mimo o 1.5e-6.
    assert abs(result["home_win_probability"] + result["draw_probability"] + result["away_win_probability"] - 1.0) < 2e-6
