"""Cutoff-safe 1X2 probability calibration (Platt / temperature scaling) and diagnostics."""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

EPS = 1e-6
DEFAULT_CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "config", "calibration_params.json"
)


def _clamp_prob(p: float) -> float:
    return max(EPS, min(1.0 - EPS, float(p)))


def _logit(p: float) -> float:
    p = _clamp_prob(p)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    x = max(-30.0, min(30.0, float(x)))
    return 1.0 / (1.0 + math.exp(-x))


def _normalize_triple(probs: Tuple[float, float, float]) -> Tuple[float, float, float]:
    total = sum(probs)
    if total <= 0 or not math.isfinite(total):
        return (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
    return (probs[0] / total, probs[1] / total, probs[2] / total)


def brier_score_1x2(
    predictions: Sequence[Tuple[float, float, float]],
    outcomes: Sequence[int],
) -> Optional[float]:
    """Multiclass Brier score for 1X2 outcomes (0=home, 1=draw, 2=away)."""
    if not predictions or len(predictions) != len(outcomes):
        return None
    total = 0.0
    for probs, outcome in zip(predictions, outcomes):
        for idx in range(3):
            target = 1.0 if idx == outcome else 0.0
            total += (float(probs[idx]) - target) ** 2
    return total / len(predictions)


def calibration_curve(
    predictions: Sequence[Tuple[float, float, float]],
    outcomes: Sequence[int],
    *,
    bins: int = 10,
) -> Dict[str, Any]:
    """Compute reliability bins and Expected Calibration Error (ECE) across 1X2."""
    if not predictions or len(predictions) != len(outcomes) or bins < 1:
        return {"ece": None, "bins": []}
    bucket_preds: List[List[float]] = [[] for _ in range(bins)]
    bucket_hits: List[List[float]] = [[] for _ in range(bins)]
    for probs, outcome in zip(predictions, outcomes):
        for idx in range(3):
            p = _clamp_prob(probs[idx])
            hit = 1.0 if idx == outcome else 0.0
            b = min(bins - 1, int(p * bins))
            bucket_preds[b].append(p)
            bucket_hits[b].append(hit)
    total_obs = 3 * len(predictions)
    ece = 0.0
    bin_rows = []
    for idx in range(bins):
        count = len(bucket_preds[idx])
        if count == 0:
            continue
        mean_pred = sum(bucket_preds[idx]) / count
        mean_obs = sum(bucket_hits[idx]) / count
        ece += (count / total_obs) * abs(mean_pred - mean_obs)
        bin_rows.append({
            "bin": idx,
            "count": count,
            "mean_predicted": round(mean_pred, 4),
            "mean_observed": round(mean_obs, 4),
        })
    return {"ece": round(ece, 6), "bins": bin_rows}


class PlattCalibrator:
    """Per-class Platt scaling for 1X2 probabilities with simplex renormalization."""

    def __init__(self, params: Optional[Mapping[str, Tuple[float, float]]] = None) -> None:
        default = {"home": (1.0, 0.0), "draw": (1.0, 0.0), "away": (1.0, 0.0)}
        if params:
            for key in ("home", "draw", "away"):
                if key in params and len(params[key]) == 2:
                    a, b = float(params[key][0]), float(params[key][1])
                    if math.isfinite(a) and math.isfinite(b):
                        default[key] = (a, b)
        self.params: Dict[str, Tuple[float, float]] = default

    @classmethod
    def fit(
        cls,
        predictions: Sequence[Tuple[float, float, float]],
        outcomes: Sequence[int],
        *,
        lr: float = 0.05,
        steps: int = 250,
        l2: float = 0.01,
    ) -> "PlattCalibrator":
        """Fit Platt scaling parameters strictly on supplied historical observations."""
        if len(predictions) < 10 or len(predictions) != len(outcomes):
            return cls()
        keys = ("home", "draw", "away")
        fitted: Dict[str, Tuple[float, float]] = {}
        n = float(len(predictions))
        for idx, key in enumerate(keys):
            logits = [_logit(p[idx]) for p in predictions]
            targets = [1.0 if o == idx else 0.0 for o in outcomes]
            a, b = 1.0, 0.0
            for _ in range(steps):
                grad_a = 0.0
                grad_b = 0.0
                for z, y in zip(logits, targets):
                    pred = _sigmoid(a * z + b)
                    diff = pred - y
                    grad_a += diff * z
                    grad_b += diff
                grad_a = grad_a / n + l2 * (a - 1.0)
                grad_b = grad_b / n + l2 * b
                a -= lr * grad_a
                b -= lr * grad_b
                a = max(0.25, min(4.0, a))
                b = max(-2.0, min(2.0, b))
            fitted[key] = (round(a, 6), round(b, 6))
        return cls(fitted)

    def calibrate(self, p_home: float, p_draw: float, p_away: float) -> Tuple[float, float, float]:
        """Apply calibration to raw 1X2 probabilities and renormalize to sum to 1."""
        raw = (p_home, p_draw, p_away)
        keys = ("home", "draw", "away")
        calibrated = []
        for prob, key in zip(raw, keys):
            a, b = self.params[key]
            calibrated.append(_sigmoid(a * _logit(prob) + b))
        return _normalize_triple((calibrated[0], calibrated[1], calibrated[2]))

    def to_dict(self) -> Dict[str, List[float]]:
        return {k: [v[0], v[1]] for k, v in self.params.items()}

    def save(self, path: Optional[str] = None, metadata: Optional[Mapping[str, Any]] = None) -> str:
        target = path or DEFAULT_CONFIG_PATH
        os.makedirs(os.path.dirname(target), exist_ok=True)
        payload: Dict[str, Any] = {"method": "platt", "params": self.to_dict()}
        if metadata:
            payload.update(metadata)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        return target

    @classmethod
    def load(cls, path: Optional[str] = None) -> Optional["PlattCalibrator"]:
        target = path or DEFAULT_CONFIG_PATH
        if not os.path.exists(target):
            return None
        try:
            with open(target, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            params = data.get("params") if isinstance(data, dict) else None
            if not isinstance(params, dict):
                return None
            return cls({k: (float(v[0]), float(v[1])) for k, v in params.items() if isinstance(v, list) and len(v) == 2})
        except Exception:
            return None


def log_loss_1x2(
    predictions: Sequence[Tuple[float, float, float]],
    outcomes: Sequence[int],
) -> Optional[float]:
    """Mean multiclass log-loss for 1X2 outcomes (0=home, 1=draw, 2=away)."""
    if not predictions or len(predictions) != len(outcomes):
        return None
    total = 0.0
    for probs, outcome in zip(predictions, outcomes):
        total += -math.log(_clamp_prob(probs[int(outcome)]))
    return total / len(predictions)


def load_out_of_sample_predictions(db_path: str,
                                   model_version: Optional[str] = None) -> List[Dict[str, Any]]:
    """\u017div\u00e9 p\u0159edz\u00e1pasov\u00e9 (out-of-sample) predikce s v\u00fdsledky; posledn\u00ed predikce p\u0159ed v\u00fdkopem na z\u00e1pas, chronologicky."""
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as conn:
            conn.row_factory = sqlite3.Row
            sql = """
                WITH eligible AS (
                    SELECT p.match_id, p.created_at, p.model_version, m.scheduled_at,
                           p.home_win_probability, p.draw_probability, p.away_win_probability,
                           s.home_goals, s.away_goals,
                           ROW_NUMBER() OVER (PARTITION BY p.match_id ORDER BY p.created_at DESC, p.id DESC) AS rank
                    FROM match_predictions p
                    JOIN matches m ON m.id = p.match_id
                    JOIN match_statistics s ON s.match_id = m.id
                    WHERE s.home_goals IS NOT NULL AND s.away_goals IS NOT NULL
                      AND p.created_at <= m.scheduled_at
                )
                SELECT * FROM eligible WHERE rank = 1
            """
            params: List[Any] = []
            if model_version:
                sql += " AND model_version = ?"
                params.append(model_version)
            sql += " ORDER BY scheduled_at ASC, match_id ASC"
            rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []
    out: List[Dict[str, Any]] = []
    for row in rows:
        home_goals, away_goals = int(row["home_goals"]), int(row["away_goals"])
        out.append({
            "match_id": int(row["match_id"]),
            "scheduled_at": row["scheduled_at"],
            "model_version": row["model_version"],
            "home": float(row["home_win_probability"]),
            "draw": float(row["draw_probability"]),
            "away": float(row["away_win_probability"]),
            "outcome": 0 if home_goals > away_goals else (1 if home_goals == away_goals else 2),
        })
    return out


def fit_calibration_artifact(
    db_path: str,
    config_path: Optional[str] = None,
    valid_fraction: float = 0.3,
    min_improvement: float = 0.001,
    min_valid: int = 20,
    model_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Fituje Platt kalibr\u00e1tor jen z d\u0159\u00edv\u011bj\u0161\u00edch out-of-sample predikc\u00ed a zapisuje verzovan\u00fd config jen p\u0159i potvrzen\u00e9m p\u0159\u00ednosu na pozd\u011bj\u0161\u00ed, \u010dasov\u011b odd\u011blen\u00e9 valida\u010dn\u00ed \u010d\u00e1sti; jinak z\u016fst\u00e1vaj\u00ed predikce explicitn\u011b nekalibrovan\u00e9."""
    rows = load_out_of_sample_predictions(db_path, model_version)
    preds = [(r["home"], r["draw"], r["away"]) for r in rows]
    outcomes = [int(r["outcome"]) for r in rows]
    n = len(rows)
    split = int(n * (1.0 - valid_fraction))
    fit_rows, valid_rows = rows[:split], rows[split:]

    def period(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        if not items:
            return {"n": 0, "from": None, "to": None}
        times = [str(i["scheduled_at"]) for i in items]
        return {"n": len(items), "from": min(times), "to": max(times)}

    result: Dict[str, Any] = {
        "n_total": n, "n_fit": len(fit_rows), "n_valid": len(valid_rows),
        "periods": {"fit": period(fit_rows), "valid": period(valid_rows)},
        "confirmed": False, "params": None,
    }
    if len(fit_rows) < 10 or len(valid_rows) < min_valid:
        result["note"] = (f"M\u00e1lo out-of-sample predikc\u00ed (fit {len(fit_rows)}, "
                          f"validace {len(valid_rows)}) \u2013 kalibr\u00e1tor se nezap\u00ed\u0161e.")
        return result
    calibrator = PlattCalibrator.fit(
        [(r["home"], r["draw"], r["away"]) for r in fit_rows],
        [int(r["outcome"]) for r in fit_rows],
    )
    valid_preds = [(r["home"], r["draw"], r["away"]) for r in valid_rows]
    valid_outcomes = [int(r["outcome"]) for r in valid_rows]
    raw_brier = brier_score_1x2(valid_preds, valid_outcomes)
    raw_log_loss = log_loss_1x2(valid_preds, valid_outcomes)
    calibrated_preds = [calibrator.calibrate(*p) for p in valid_preds]
    cal_brier = brier_score_1x2(calibrated_preds, valid_outcomes)
    cal_log_loss = log_loss_1x2(calibrated_preds, valid_outcomes)
    result.update({
        "valid_brier_raw": round(raw_brier, 5),
        "valid_brier_calibrated": round(cal_brier, 5),
        "valid_log_loss_raw": round(raw_log_loss, 5),
        "valid_log_loss_calibrated": round(cal_log_loss, 5),
    })
    confirmed = (raw_brier - cal_brier >= min_improvement) and (cal_log_loss <= raw_log_loss)
    if not confirmed:
        result["note"] = ("Kalibrace nezlep\u0161ila valida\u010dn\u00ed \u010d\u00e1st \u2013 predikce z\u016fst\u00e1vaj\u00ed "
                          "explicitn\u011b nekalibrovan\u00e9.")
        return result
    result["confirmed"] = True
    result["params"] = calibrator.to_dict()
    calibrator.save(config_path, metadata={
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_version": model_version,
        "n_fit": len(fit_rows), "n_valid": len(valid_rows),
        "valid_brier_raw": round(raw_brier, 5),
        "valid_brier_calibrated": round(cal_brier, 5),
        "valid_log_loss_raw": round(raw_log_loss, 5),
        "valid_log_loss_calibrated": round(cal_log_loss, 5),
        "periods": result["periods"],
    })
    return result
