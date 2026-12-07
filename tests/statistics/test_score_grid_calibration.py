"""Po kalibraci musí matice přesných skóre souhlasit s kalibrovanými 1X2 pravděpodobnostmi."""
from app.statistics.score_predictor import ExactScorePredictor as P


class _FixedCalibrator:
    def calibrate(self, p_home, p_draw, p_away):
        return 0.60, 0.30, 0.10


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


H, A = 1, 2


def test_scale_grid_sectors_matches_target_1x2():
    grid = {(0, 0): 0.10, (1, 1): 0.12, (2, 2): 0.03,
            (1, 0): 0.20, (2, 0): 0.15, (2, 1): 0.10,
            (0, 1): 0.10, (0, 2): 0.05, (1, 2): 0.15}
    scaled = P._scale_grid_sectors(grid, 0.60, 0.30, 0.10)
    assert abs(sum(v for (h, a), v in scaled.items() if h > a) - 0.60) < 1e-12
    assert abs(sum(v for (h, a), v in scaled.items() if h == a) - 0.30) < 1e-12
    assert abs(sum(v for (h, a), v in scaled.items() if h < a) - 0.10) < 1e-12
    assert abs(sum(scaled.values()) - 1.0) < 1e-12


def test_scale_grid_sectors_keeps_grid_when_sector_empty():
    grid = {(1, 0): 0.6, (1, 1): 0.4}
    assert P._scale_grid_sectors(grid, 0.60, 0.30, 0.10) is grid


def _predict_with_fixed_calibrator():
    rows = [_row(100 + i, H, A, 2, 1, f"2026-10-{10 + i}T17:00:00+00:00") for i in range(1, 5)]
    result = P.predict(rows, H, A, calibrator=_FixedCalibrator())
    assert result is not None
    return result


def test_predict_uses_calibrated_1x2_and_flags_grid():
    result = _predict_with_fixed_calibrator()
    assert (result["home_win_probability"], result["draw_probability"], result["away_win_probability"]) == (0.60, 0.30, 0.10)
    assert result["factors"]["score_grid_calibrated"] is True
    assert result["factors"]["raw_1x2_probabilities"] != {"home": 0.60, "draw": 0.30, "away": 0.10}


def test_calibrated_top_scores_stay_within_sector_probabilities():
    result = _predict_with_fixed_calibrator()
    for key, value in result["score_probabilities"].items():
        h, a = (int(x) for x in key.split("-"))
        if h > a:
            assert value <= 0.60 + 1e-9
        elif h == a:
            assert value <= 0.30 + 1e-9
        else:
            assert value <= 0.10 + 1e-9
