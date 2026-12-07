"""Dom\u00e1c\u00ed v\u00fdhoda nesm\u00ed b\u00fdt zapo\u010dtena dvakr\u00e1t, kdy\u017e venue split u\u017e je zabudovan\u00fd v ratech t\u00fdmu."""
from app.statistics.score_predictor import ExactScorePredictor as P


def _row(match_id, home_id, away_id, hg, ag, scheduled):
    return {
        "match_id": match_id,
        "home_team_id": home_id,
        "away_team_id": away_id,
        "home_goals": hg,
        "away_goals": ag,
        "home_xg": None,
        "away_xg": None,
        "home_xga": None,
        "away_xga": None,
        "scheduled_at": scheduled,
    }


H, A, F = 1, 2, 3


def _home_split_rows():
    return [_row(100 + i, H, F, 2, 1, f"2026-10-{10 + i}T17:00:00+00:00") for i in range(1, 5)]


def _away_split_rows():
    return [_row(200 + i, F, A, 1, 2, f"2026-10-{10 + i}T17:00:00+00:00") for i in range(1, 5)]


def _extra_home_matches(team, start_id, day):
    return [_row(start_id, team, F, 1, 1, f"2026-11-{day}T17:00:00+00:00"),
            _row(start_id + 1, team, F, 1, 1, f"2026-11-{day + 1}T17:00:00+00:00")]


def _home_advantage(rows):
    result = P.predict(rows, H, A)
    assert result is not None
    return result["factors"]["home_advantage"]


def test_home_advantage_not_double_counted_when_home_side_split():
    rows = _home_split_rows() + _extra_home_matches(A, 300, 1)
    assert _home_advantage(rows) == P.HOME_ADV_SPLIT


def test_home_advantage_not_double_counted_when_away_side_split():
    rows = _away_split_rows() + _extra_home_matches(H, 300, 1)
    assert _home_advantage(rows) == P.HOME_ADV_SPLIT


def test_home_advantage_no_split_when_neither_side_split():
    rows = _extra_home_matches(H, 300, 1) + _extra_home_matches(A, 310, 3)
    assert _home_advantage(rows) == P.HOME_ADV_NO_SPLIT


def test_home_advantage_split_when_both_sides_split():
    rows = _home_split_rows() + _away_split_rows()
    assert _home_advantage(rows) == P.HOME_ADV_SPLIT
