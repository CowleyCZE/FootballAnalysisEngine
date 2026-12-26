"""Walk-forward backtest a kalibrace modelu `poisson-dc-context-v5` (TODO 11.10, bod 2).

Pro každý odehraný zápas v DB se predikce spočítá jen z dat dostupných PŘED výkopem (stejné
vstupy jako ve StatisticalEngine, cutoff = výkop), a porovná se se skutečným výsledkem.
Metriky: úspěšnost 1-X-2, Brier score, log-loss, zásah přesného skóre, MAE gólů a Brier skill
proti klimatologii (konstantní frekvence výsledků).

Ladění je časově rozdělené na tři části (56 % vývoj, 14 % validace, 30 % nedotčený test). Konfigurace se
zapíše jen s příznakem --write-config a jen když zlepšení potvrdí validační část; test se k výběru nepoužívá.

Použití:
    python -m app.statistics.backtest --db database/football.db --competition "Chance Liga"
    python -m app.statistics.backtest --db database/football.db --tune --write-config
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import random
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from app.statistics.dataset_version import xg_dataset_version
from app.statistics.repository import StatisticsRepository
from app.statistics.score_predictor import ExactScorePredictor, ModelParams

HISTORY_LIMIT = 20
H2H_LIMIT = 8
TRAIN_FRACTION = 0.56  # vývojová část (výběr parametrů)
VALID_FRACTION = 0.14  # validační část rozhoduje o zápisu configu
MIN_HOLDOUT = 30  # méně zápasů v validační části = výsledek je jen šum, konfigurace se nezapíše
MIN_IMPROVEMENT = 0.001  # minimální zlepšení Brier score na holdoutu

DEFAULT_GRID: Dict[str, Sequence[float]] = {
    "DC_RHO": (-0.12, -0.08, -0.04, 0.0),
    "PRIOR_WEIGHT": (1.0, 1.5, 2.5),
    "FORM_DECAY": (0.08, 0.14, 0.22),
    "XG_WEIGHT": (0.20, 0.35, 0.50),
    "HOME_ADV_SPLIT": (1.00, 1.03, 1.06),
    "HOME_ADV_NO_SPLIT": (1.04, 1.08, 1.12),
}

# TODO 11.19: rozšířené ladnění síly soupeřů. Úplná mřížka by byla příliš velká, proto se prochází po jednom
# parametru (coordinate descent) z nejlepších základních hodnot a změna se přijme jen při zlepšení na tréninku.
# Váhy kontextových multiplikátorů (únava, motivace, rivalita, absence) se neladí: backtest nemá k historickým
# zápasům bezpečně datovaný kontext (jinak by unikala budoucnost) – vyžaduje živé predikce z `match_predictions`.
EXTENDED_GRID: Dict[str, Sequence[float]] = {
    "RATING_SHRINK": (2.0, 5.0, 8.0, 12.0),
    "RATING_MIN": (0.5, 0.6, 0.7),
    "RATING_MAX": (1.4, 1.6, 1.8),
    # Hodnoty za okraji základní mřížky (běh 30. 10. 2026: 5 ze 6 parametrů skončilo na okraji mřížky).
    "DC_RHO": (-0.04, 0.0, 0.03),
    "PRIOR_WEIGHT": (0.5, 0.75, 1.0),
    "FORM_DECAY": (0.04, 0.06, 0.08),
    "HOME_ADV_SPLIT": (1.06, 1.09),
    "HOME_ADV_NO_SPLIT": (1.00, 1.02, 1.04),
}
MIN_REFINE_GAIN = 0.00005  # minimální zlepšení Brier na tréninku pro přijetí změny jednoho parametru
RETUNE_EVERY_MATCHES = 50  # po tolika nových zápasech doporučit nové ladnění


# --- Čisté metriky -----------------------------------------------------------------------------

def outcome_index(home_goals: int, away_goals: int) -> int:
    """0 = výhra domácích, 1 = remíza, 2 = výhra hostů."""
    return 0 if home_goals > away_goals else (1 if home_goals == away_goals else 2)


def score_one(pred: Mapping[str, Any], home_goals: int, away_goals: int) -> Dict[str, float]:
    probs = (
        float(pred["home_win_probability"]),
        float(pred["draw_probability"]),
        float(pred["away_win_probability"]),
    )
    actual = outcome_index(home_goals, away_goals)
    brier = sum((p - (1.0 if i == actual else 0.0)) ** 2 for i, p in enumerate(probs))
    return {
        "outcome": actual,
        "correct": 1.0 if max(range(3), key=lambda i: probs[i]) == actual else 0.0,
        "brier": brier,
        "log_loss": -math.log(max(probs[actual], 1e-12)),
        "exact": 1.0 if (int(pred["predicted_home_goals"]), int(pred["predicted_away_goals"])) == (home_goals, away_goals) else 0.0,
        "goals_abs_error": (abs(float(pred["expected_home_goals"]) - home_goals)
                            + abs(float(pred["expected_away_goals"]) - away_goals)) / 2.0,
    }


def summarize(items: Sequence[Mapping[str, float]]) -> Dict[str, Any]:
    n = len(items)
    if n == 0:
        return {"n": 0}
    freq = [sum(1 for it in items if int(it["outcome"]) == k) / n for k in range(3)]
    baseline_brier = sum(
        sum((freq[i] - (1.0 if i == int(it["outcome"]) else 0.0)) ** 2 for i in range(3)) for it in items
    ) / n
    brier = sum(it["brier"] for it in items) / n
    return {
        "n": n,
        "accuracy_1x2": round(sum(it["correct"] for it in items) / n, 4),
        "baseline_accuracy_home_always": round(freq[0], 4),
        "brier": round(brier, 5),
        "baseline_brier": round(baseline_brier, 5),
        "brier_skill": round(1.0 - brier / baseline_brier, 5) if baseline_brier > 0 else None,
        "log_loss": round(sum(it["log_loss"] for it in items) / n, 5),
        "exact_score_hit": round(sum(it["exact"] for it in items) / n, 4),
        "goals_mae": round(sum(it["goals_abs_error"] for it in items) / n, 4),
        "outcome_frequencies": {"home": round(freq[0], 4), "draw": round(freq[1], 4), "away": round(freq[2], 4)},
    }


# --- Vstupy z DB (bez úniku dat) ----------------------------------------------------------------

def build_inputs(db_path: str, competition: Optional[str] = None, min_history: int = 5) -> List[Dict[str, Any]]:
    """Pro každý odehraný zápas načte vstupy predikce platné před jeho výkopem (cutoff = výkop)."""
    repo = StatisticsRepository(db_path)
    sql = (
        "SELECT m.id AS match_id, m.home_team_id, m.away_team_id, m.scheduled_at, m.season, ms.home_goals, ms.away_goals "
        "FROM matches m JOIN match_statistics ms ON ms.match_id = m.id "
        "WHERE ms.home_goals IS NOT NULL AND ms.away_goals IS NOT NULL AND m.scheduled_at IS NOT NULL"
    )
    params: List[Any] = []
    if competition:
        sql += " AND (m.competition = ? OR m.competition_id IN (SELECT id FROM competitions WHERE name = ?))"
        params += [competition, competition]
    sql += " ORDER BY m.scheduled_at ASC, m.id ASC"
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        targets = [dict(r) for r in conn.execute(sql, params).fetchall()]

    inputs: List[Dict[str, Any]] = []
    for t in targets:
        kickoff = t["scheduled_at"]
        hid, aid, mid = int(t["home_team_id"]), int(t["away_team_id"]), int(t["match_id"])
        home_rows = repo.get_team_recent_matches(hid, kickoff, limit=HISTORY_LIMIT, before_kickoff=kickoff)
        away_rows = repo.get_team_recent_matches(aid, kickoff, limit=HISTORY_LIMIT, before_kickoff=kickoff)
        if len(home_rows) < min_history or len(away_rows) < min_history:
            continue
        history = {int(r["match_id"]): r for r in home_rows + away_rows}
        ordered = sorted(history.values(), key=lambda r: str(r.get("scheduled_at") or ""), reverse=True)
        inputs.append({
            "match_id": mid, "home_team_id": hid, "away_team_id": aid, "scheduled_at": kickoff,
            "season": t["season"],
            "home_goals": int(t["home_goals"]), "away_goals": int(t["away_goals"]),
            "rows": ordered,
            "h2h_rows": repo.get_head_to_head(hid, aid, kickoff, limit=H2H_LIMIT, before_kickoff=kickoff),
            "league_stats": repo.get_league_goal_stats(mid, kickoff),
            "league_rows": repo.get_league_matches(mid, kickoff),
        })
    return inputs


def evaluate(inputs: Sequence[Mapping[str, Any]], params: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """Spočítá metriky modelu s danými parametry (None = výchozí hodnoty z kódu)."""
    cfg = ModelParams.resolve(params)
    items: List[Dict[str, float]] = []
    for inp in inputs:
        pred = ExactScorePredictor.predict(
            list(inp["rows"]), int(inp["home_team_id"]), int(inp["away_team_id"]),
            h2h_rows=list(inp["h2h_rows"]), league_stats=inp["league_stats"], league_rows=inp["league_rows"],
            params=cfg,
        )
        if pred:
            items.append(score_one(pred, int(inp["home_goals"]), int(inp["away_goals"])))
    return summarize(items)


# --- Walk-forward report (TODO 14) ---------------------------------------------------------------

def _period(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    if not items:
        return {"n": 0, "from": None, "to": None}
    times = sorted(str(i.get("scheduled_at") or "") for i in items)
    return {"n": len(items), "from": times[0], "to": times[-1]}


def time_split(inputs: Sequence[Mapping[str, Any]], dev_fraction: float = 0.56,
               valid_fraction: float = 0.14) -> tuple:
    """Chronologicky rozdeli vstupy na vyvoj, validaci a nedotceny zaverecny test (bez prekryvu)."""
    ordered = sorted(inputs, key=lambda i: (str(i.get("scheduled_at") or ""), int(i["match_id"])))
    dev_end = int(len(ordered) * dev_fraction)
    valid_end = int(len(ordered) * (dev_fraction + valid_fraction))
    return ordered[:dev_end], ordered[dev_end:valid_end], ordered[valid_end:]


def _score_inputs(inputs: Sequence[Mapping[str, Any]],
                  params: Optional[Mapping[str, float]] = None) -> List[Dict[str, Any]]:
    scored: List[Dict[str, Any]] = []
    cfg = ModelParams.resolve(params)
    for inp in inputs:
        if "rows" not in inp:
            continue
        pred = ExactScorePredictor.predict(
            list(inp["rows"]), int(inp["home_team_id"]), int(inp["away_team_id"]),
            h2h_rows=list(inp["h2h_rows"]), league_stats=inp["league_stats"], league_rows=inp["league_rows"],
            params=cfg,
        )
        if not pred:
            continue
        item = score_one(pred, int(inp["home_goals"]), int(inp["away_goals"]))
        item["match_id"] = int(inp["match_id"])
        item["scheduled_at"] = inp["scheduled_at"]
        item["season"] = inp.get("season")
        item["probs"] = [
            float(pred["home_win_probability"]),
            float(pred["draw_probability"]),
            float(pred["away_win_probability"]),
        ]
        scored.append(item)
    return scored


def expanding_baseline_scores(items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Jednoduchy ligovy baseline: expandujici frekvence 1-X-2 ze vsech drivejsich zapasu (zacatek 1/3, 1/3, 1/3)."""
    out: List[Dict[str, Any]] = []
    counts = [0, 0, 0]
    for it in items:
        outcome = int(it["outcome"])
        total = sum(counts)
        probs = (1.0 / 3.0,) * 3 if total == 0 else tuple(c / total for c in counts)
        out.append({
            "outcome": outcome,
            "probs": list(probs),
            "brier": sum((p - (1.0 if i == outcome else 0.0)) ** 2 for i, p in enumerate(probs)),
            "log_loss": -math.log(max(probs[outcome], 1e-12)),
            "correct": 1.0 if max(range(3), key=lambda i: probs[i]) == outcome else 0.0,
        })
        counts[outcome] += 1
    return out


def summarize_baseline(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    n = len(items)
    if n == 0:
        return {"n": 0}
    return {
        "n": n,
        "accuracy_1x2": round(sum(it["correct"] for it in items) / n, 4),
        "brier": round(sum(it["brier"] for it in items) / n, 5),
        "log_loss": round(sum(it["log_loss"] for it in items) / n, 5),
    }


def calibration_curve(items: Sequence[Mapping[str, Any]], n_bins: int = 10) -> Dict[str, List[Dict[str, Any]]]:
    """Kalibracni krivka 1-X-2: v kazde slupce predikovane pravdepodobnosti empiricka frekvence vysledku."""
    labels = ("home", "draw", "away")
    curves: Dict[str, List[Dict[str, Any]]] = {}
    for k, label in enumerate(labels):
        bins: List[Dict[str, Any]] = []
        for b in range(n_bins):
            lo, hi = b / n_bins, (b + 1) / n_bins
            sel = [
                it for it in items
                if (lo <= it["probs"][k] < hi) or (b == n_bins - 1 and it["probs"][k] == hi)
            ]
            if sel:
                bins.append({
                    "bin": b,
                    "n": len(sel),
                    "mean_predicted": round(sum(it["probs"][k] for it in sel) / len(sel), 4),
                    "empirical_rate": round(sum(1 for it in sel if int(it["outcome"]) == k) / len(sel), 4),
                })
        curves[label] = bins
    return curves


def bootstrap_ci(items: Sequence[Mapping[str, Any]], n_bootstrap: int = 500,
                 seed: int = 20260101) -> Dict[str, Any]:
    """95% bootstrap intervaly pro Brier, log-loss a presnost 1-X-2 (pevny seed = reprodukovatelne)."""
    rng = random.Random(seed)
    n = len(items)
    if n == 0:
        return {"n": 0, "n_bootstrap": n_bootstrap, "seed": seed}
    briers: List[float] = []
    log_losses: List[float] = []
    accuracies: List[float] = []
    for _ in range(n_bootstrap):
        sample = [items[rng.randrange(n)] for _ in range(n)]
        briers.append(sum(it["brier"] for it in sample) / n)
        log_losses.append(sum(it["log_loss"] for it in sample) / n)
        accuracies.append(sum(it["correct"] for it in sample) / n)

    def ci95(values: List[float]) -> List[float]:
        ordered = sorted(values)
        return [round(ordered[int(0.025 * n_bootstrap)], 5),
                round(ordered[min(n_bootstrap - 1, int(0.975 * n_bootstrap))], 5)]

    return {
        "n": n, "n_bootstrap": n_bootstrap, "seed": seed,
        "brier_ci95": ci95(briers),
        "log_loss_ci95": ci95(log_losses),
        "accuracy_1x2_ci95": ci95(accuracies),
    }


def load_tuned_params(config_path: str) -> Optional[Dict[str, float]]:
    try:
        import yaml
        with open(config_path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        params = data.get("params") or {}
        loaded = {str(k): float(v) for k, v in params.items()}
        return loaded or None
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        return None


def per_season_summary(inputs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    seasons: Dict[str, List[Mapping[str, Any]]] = {}
    for inp in inputs:
        seasons.setdefault(str(inp.get("season") or "nezn\u00e1m\u00e1"), []).append(inp)
    return {season: evaluate(group) for season, group in sorted(seasons.items())}


def odds_baseline_availability(db_path: str) -> Dict[str, Any]:
    try:
        with sqlite3.connect(db_path) as conn:
            rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall()
    except sqlite3.Error as exc:
        return {"available": False, "note": f"DB nelze otev\u0159\u00edt ({type(exc).__name__})."}
    for name, sql in rows:
        text = f"{name} {sql or ''}".lower()
        if "odd" in text or "kurz" in text:
            return {"available": True, "table": name}
    return {"available": False,
            "note": "Historick\u00e9 kurzy nejsou v DB \u2013 kurzov\u00fd baseline se ne\u010d\u00edslov\u00e1."}


def walk_forward_report(db_path: str, competition: Optional[str] = None, min_history: int = 5,
                        dev_fraction: float = 0.56, valid_fraction: float = 0.14,
                        n_bootstrap: int = 500, seed: int = 20260101,
                        config_path: str = "config/model_params.yaml") -> Dict[str, Any]:
    """Expanding-origin backtest: \u010dasov\u011b odd\u011blen\u00fd v\u00fdvoj, validace a nedot\u010den\u00fd z\u00e1v\u011bre\u010dn\u00fd test."""
    inputs = build_inputs(db_path, competition, min_history)
    dev, valid, test = time_split(inputs, dev_fraction, valid_fraction)
    test_scores = _score_inputs(test)
    report: Dict[str, Any] = {
        "cutoff": "kickoff (predikce jen z dat p\u0159ed v\u00fdkopem)",
        "split_fractions": {"dev": dev_fraction, "valid": valid_fraction},
        "n_total": len(inputs), "n_dev": len(dev), "n_valid": len(valid), "n_test": len(test),
        "periods": {"dev": _period(dev), "valid": _period(valid), "test": _period(test)},
        "model": {
            "dev": summarize(_score_inputs(dev)),
            "valid": summarize(_score_inputs(valid)),
            "test": summarize(test_scores),
        },
        "baseline_expanding_league": summarize_baseline(expanding_baseline_scores(test_scores)),
        "calibration_test": calibration_curve(test_scores),
        "uncertainty_test": bootstrap_ci(test_scores, n_bootstrap=n_bootstrap, seed=seed),
        "per_season": per_season_summary(inputs),
        "odds_baseline": odds_baseline_availability(db_path),
    }
    tuned = load_tuned_params(config_path)
    if tuned:
        report["tuned_test"] = summarize(_score_inputs(test, tuned))
    return report


# --- Ladění s holdoutem -----------------------------------------------------------------------

def refine_extended(train: Sequence[Mapping[str, Any]], start: Mapping[str, float],
                    extended_grid: Optional[Mapping[str, Sequence[float]]] = None) -> Dict[str, float]:
    """Jeden průchod coordinate descent přes rozšířené parametry; mění se jen při zlepšení tréninkového Brier."""
    grid = dict(extended_grid if extended_grid is not None else EXTENDED_GRID)
    defaults = dict(ExactScorePredictor._DEFAULT_PARAMS)
    current = dict(start)
    for key, values in grid.items():
        current.setdefault(key, defaults[key])
    best_brier = evaluate(train, current).get("brier", float("inf"))
    for key, values in grid.items():
        best_value = current[key]
        for value in values:
            if value == current[key]:
                continue
            candidate = dict(current)
            candidate[key] = value
            # RATING_MIN musí zůstat pod 1,0 a RATING_MAX nad 1,0 (jinak by se mezí ztratil smysl).
            if candidate.get("RATING_MIN", 0.6) >= 1.0 or candidate.get("RATING_MAX", 1.6) <= 1.0:
                continue
            brier = evaluate(train, candidate).get("brier", float("inf"))
            if brier < best_brier - MIN_REFINE_GAIN:
                best_brier, best_value = brier, value
        current[key] = best_value
    return current


def tune(inputs: Sequence[Mapping[str, Any]], grid: Optional[Mapping[str, Sequence[float]]] = None,
         train_fraction: float = TRAIN_FRACTION, valid_fraction: float = VALID_FRACTION,
         extended: bool = False, extended_grid: Optional[Mapping[str, Sequence[float]]] = None) -> Dict[str, Any]:
    """Ladění na časově oddělených částech: vývoj (výběr parametrů), validace (rozhodnutí o zápisu), nedotčený test."""
    grid = dict(grid or DEFAULT_GRID)
    ordered = sorted(inputs, key=lambda i: (str(i.get("scheduled_at") or ""), int(i["match_id"])))
    train_end = int(len(ordered) * train_fraction)
    valid_end = int(len(ordered) * (train_fraction + valid_fraction))
    train, valid, test = ordered[:train_end], ordered[train_end:valid_end], ordered[valid_end:]
    defaults = dict(ExactScorePredictor._DEFAULT_PARAMS)

    def period(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        if not items:
            return {"n": 0, "from": None, "to": None}
        times = [str(i.get("scheduled_at") or "") for i in items]
        return {"n": len(items), "from": min(times), "to": max(times)}

    result: Dict[str, Any] = {
        "n_train": len(train), "n_valid": len(valid), "n_holdout": len(test), "n_total": len(ordered),
        "periods": {"train": period(train), "valid": period(valid), "test": period(test)},
        "split_fractions": {"train": train_fraction, "valid": valid_fraction},
        "grid": {k: list(v) for k, v in grid.items()},
        "default_params": defaults, "default_train": evaluate(train),
        "default_valid": evaluate(valid), "default_test": evaluate(test),
        "recommended": False, "best_params": None, "test_untouched": True,
    }
    if len(train) < 20 or not train:
        result["note"] = "Příliš málo zápasů pro ladění (potřeba aspoň 20 v tréninkové části)."
        return result

    keys = list(grid)
    best_params: Optional[Dict[str, float]] = None
    best_key = (float("inf"), float("inf"))
    for combo in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, combo))
        summary = evaluate(train, params)
        # Při shodě vyhrává kombinace blíž výchozím hodnotám (menší riziko přeučení).
        distance = sum(abs(params[k] - defaults[k]) / max(1e-9, abs(defaults[k])) for k in keys)
        key = (round(summary.get("brier", float("inf")), 6), distance)
        if key < best_key:
            best_params, best_key = params, key
    if extended and best_params is not None:
        best_params = refine_extended(train, best_params, extended_grid)
        result["extended"] = True
    tuned_train = evaluate(train, best_params)
    tuned_valid = evaluate(valid, best_params)
    result.update({"best_params": best_params, "tuned_train": tuned_train, "tuned_valid": tuned_valid})
    # Nedotčený test: jen informativní srovnání default/tuned na části, kterou výběr parametrů nepoužil.
    result["tuned_test"] = evaluate(test, best_params)
    if valid and tuned_valid.get("n", 0) >= MIN_HOLDOUT:
        gain = result["default_valid"]["brier"] - tuned_valid["brier"]
        result["valid_brier_gain"] = round(gain, 5)
        result["recommended"] = bool(gain >= MIN_IMPROVEMENT and {**defaults, **best_params} != defaults)
        if not result["recommended"]:
            result["note"] = "Ladění nezlepšilo validační část – výchozí parametry zůstávají."
    else:
        result["note"] = f"Validace má méně než {MIN_HOLDOUT} zápasů – konfigurace se nezapisuje."
    return result


# --- Validace v\u00e1hy m\u00edch\u00e1n\u00ed g\u00f3l\u016f a xG (TODO 11) ---------------------------------------------------

def default_xg_weight_variants() -> Dict[str, float]:
    """Varianty v\u00e1hy xG: pouze g\u00f3ly, sou\u010dasn\u00fd blend, t\u011b\u017e\u00ed blend a pouze xG."""
    current = float(ExactScorePredictor._DEFAULT_PARAMS["XG_WEIGHT"])
    return {
        "goals_only": 0.0,
        "current_blend": current,
        "xg_heavy": round(min(1.0, current + 0.15), 4),
        "xg_only": 1.0,
    }


def validate_xg_weight(inputs: Sequence[Mapping[str, Any]], candidates: Optional[Mapping[str, float]] = None,
                       dev_fraction: float = TRAIN_FRACTION,
                       valid_fraction: float = VALID_FRACTION) -> Dict[str, Any]:
    """Porovn\u00e1 varianty v\u00e1hy xG na stejn\u00fdch \u010dasov\u011b odd\u011blen\u00fdch z\u00e1pasech.

    V\u00e1ha se vybere jen podle valida\u010dn\u00ed \u010d\u00e1sti; z\u00e1v\u011bre\u010dn\u00fd test se reportuje
    informativn\u011b a nikdy neovlivn\u00ed v\u00fdb\u011br (test_untouched).
    """
    weights = dict(candidates if candidates is not None else default_xg_weight_variants())
    current = float(ExactScorePredictor._DEFAULT_PARAMS["XG_WEIGHT"])
    ordered = sorted(inputs, key=lambda i: (str(i.get("scheduled_at") or ""), int(i["match_id"])))
    dev, valid, test = time_split(ordered, dev_fraction, valid_fraction)

    variants: Dict[str, Any] = {}
    for name, weight in weights.items():
        params = {"XG_WEIGHT": float(weight)}
        scored = {
            "dev": _score_inputs(dev, params),
            "valid": _score_inputs(valid, params),
            "test": _score_inputs(test, params),
        }
        variants[name] = {
            "xg_weight": float(weight),
            "dev": summarize(scored["dev"]),
            "valid": summarize(scored["valid"]),
            "test": summarize(scored["test"]),
            "calibration_valid": calibration_curve(scored["valid"]),
        }

    def selection_key(name: str) -> tuple:
        summary = variants[name]["valid"]
        brier = summary.get("brier", float("inf")) if summary.get("n", 0) else float("inf")
        return (round(brier, 6), abs(weights[name] - current))

    selected = min(variants, key=selection_key)
    selected_weight = float(weights[selected])
    n_valid = variants[selected]["valid"].get("n", 0)
    current_brier = variants["current_blend"]["valid"].get("brier")
    best_brier = variants[selected]["valid"].get("brier")
    gain = round(current_brier - best_brier, 5) if current_brier is not None and best_brier is not None else None
    recommended = bool(
        selected != "current_blend" and n_valid >= MIN_HOLDOUT
        and gain is not None and gain >= MIN_IMPROVEMENT
    )
    result: Dict[str, Any] = {
        "n_dev": len(dev), "n_valid": len(valid), "n_holdout": len(test), "n_total": len(ordered),
        "periods": {"dev": _period(dev), "valid": _period(valid), "test": _period(test)},
        "split_fractions": {"dev": dev_fraction, "valid": valid_fraction},
        "current_xg_weight": current,
        "variants": variants,
        "selected": selected,
        "selected_xg_weight": selected_weight,
        "valid_brier_gain_vs_current": gain,
        "recommended": recommended,
        "test_untouched": True,
    }
    if not variants[selected]["valid"].get("n", 0):
        result["note"] = "Valida\u010dn\u00ed \u010d\u00e1st je pr\u00e1zdn\u00e1 \u2013 v\u00e1hu nelze vyhodnotit."
    elif recommended:
        result["note"] = (
            f"Na valida\u010dn\u00ed \u010d\u00e1sti nejlep\u0161\u00ed {selected} (XG_WEIGHT={selected_weight}); "
            f"nav\u017eeinu zm\u011bny v\u00fdchoz\u00ed hodnoty potvrd\u00ed dal\u0161\u00ed lad\u011bn\u00ed."
        )
    else:
        result["note"] = "Sou\u010dasn\u00e1 v\u00e1ha z\u016fst\u00e1v\u00e1: valida\u010dn\u00ed data neprokazuj\u00ed dostate\u010dn\u00e9 zlep\u0161en\u00ed."
    return result


def write_config(path: str, tuning: Mapping[str, Any], competition: Optional[str]) -> bool:
    """Zapíše config/model_params.yaml jen při potvrzeném zlepšení na validační části."""
    if not tuning.get("recommended") or not tuning.get("best_params"):
        return False
    import yaml
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "competition": competition,
        "n_train": tuning["n_train"], "n_valid": tuning["n_valid"], "n_holdout": tuning["n_holdout"],
        "n_total": tuning["n_total"],
        "valid_brier_default": tuning["default_valid"]["brier"],
        "valid_brier_tuned": tuning["tuned_valid"]["brier"],
        "periods": tuning["periods"],
        "grid": tuning.get("grid", {}),
        "params": {k: float(v) for k, v in tuning["best_params"].items()},
    }
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(payload, handle, allow_unicode=True, sort_keys=False)
    return True


def live_feedback_summary(db_path: str) -> Dict[str, Any]:
    """Souhrn ostrých předzápasových predikcí proti skutečným výsledkům (bez seznamu zápasů; read-only)."""
    from app.statistics.prediction_feedback import prediction_feedback
    try:
        data = prediction_feedback(db_path)
    except Exception as exc:  # chybějící tabulka/DB nesmí shodit backtest
        return {"count": 0, "error": type(exc).__name__}
    return {key: data.get(key) for key in ("count", "accuracy_1x2", "brier", "exact_score_hit", "goals_mae")}


def retune_hint(matches_now: int, config_path: str = "config/model_params.yaml",
                every: int = RETUNE_EVERY_MATCHES) -> Dict[str, Any]:
    """Doporučí nové ladnění po `every` nových zápasech od posledního zápisu `model_params.yaml`."""
    tuned_on = None
    try:
        import yaml
        with open(config_path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        total = data.get("n_total")
        tuned_on = int(total) if total else int(data.get("n_train", 0)) + int(data.get("n_holdout", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        tuned_on = None
    if not tuned_on:
        return {"recommended": False, "tuned_on": None, "new_matches": None,
                "note": "Konfigurace ladnění neexistuje – není s čím porovnávat."}
    new = max(0, int(matches_now) - tuned_on)
    return {"recommended": new >= every, "tuned_on": tuned_on, "new_matches": new,
            "note": f"{new} nových zápasů od posledního ladnění (limit {every})."}


# --- Ablace signálů nedávné formy (TODO logika predikce) -------------------------------------

# Varianty ablace: produkční reference, statistické jádro, jádro + jeden signál
# a kompletní model bez jedné korekce. Produktní výchozí nastavení se nemění —
# přepínače žijí jen uvnitř jedné varianty běhu.
ABLATION_VARIANTS: Dict[str, Dict[str, Any]] = {
    "reference": {},
    "core": {"recency_weighting": False, "xg_elo": False},
    "core_plus_recency": {"xg_elo": False},
    "core_plus_xg_elo": {"recency_weighting": False},
    "full_minus_recency": {"recency_weighting": False},
    "full_minus_xg_elo": {"xg_elo": False},
    # Experimentální rating engine (TODO Přesnost tipů - opponent_ratings): časově vážený DC MLE.
    "dc_mle": {"rating_engine": "dc_mle"},
    "core_dc_mle": {"recency_weighting": False, "xg_elo": False, "rating_engine": "dc_mle"},
}


def _league_xg_events(db_path: str, kickoff: str, competition: Optional[str] = None) -> List[Dict[str, Any]]:
    """Všechny xG pozorování soutěže před kickoffem (point-in-time, bez úniku budoucnosti)."""
    sql = (
        "SELECT m.scheduled_at AS scheduled_at, m.home_team_id, m.away_team_id, "
        "ms.home_xg, ms.away_xg, ms.home_npxg, ms.away_npxg, ms.home_gs_adj_xg, ms.away_gs_adj_xg "
        "FROM matches m JOIN match_statistics ms ON ms.match_id = m.id "
        "WHERE ms.home_xg IS NOT NULL AND ms.away_xg IS NOT NULL AND m.scheduled_at < ?"
    )
    params: List[Any] = [kickoff]
    if competition:
        sql += " AND (m.competition = ? OR m.competition_id IN (SELECT id FROM competitions WHERE name = ?))"
        params += [competition, competition]
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _ablation_team_features(inp: Mapping[str, Any], xg_events: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Point-in-time team features (npxG EWMA, game-state, xg_elo) pro oba týmy."""
    from app.statistics.team_features import calculate_team_features

    home_features = calculate_team_features(int(inp["home_team_id"]), list(inp["rows"]), list(xg_events))
    away_features = calculate_team_features(int(inp["away_team_id"]), list(inp["rows"]), list(xg_events))
    return {"home": home_features, "away": away_features}


def _score_ablation_inputs(inputs: Sequence[Mapping[str, Any]], db_path: str,
                           competition: Optional[str], switches: Optional[Mapping[str, bool]] = None,
                           params: Optional[Mapping[str, float]] = None) -> List[Dict[str, Any]]:
    """Ohodnotí vstupy s dočasněm zapnutím/vypnutím ablačních přepínačů."""
    from app.statistics import score_predictor as sp

    variant = dict(switches or {})
    engine = str(variant.pop("rating_engine", None) or "heuristic")
    sp.reset_rating_engine()
    if engine != "heuristic":
        sp.set_rating_engine(engine)
    sp.set_signal_switches(**variant)
    try:
        cfg = ModelParams.resolve(params)
        scored: List[Dict[str, Any]] = []
        for inp in inputs:
            features = _ablation_team_features(inp, _league_xg_events(db_path, inp["scheduled_at"], competition))
            pred = ExactScorePredictor.predict(
                list(inp["rows"]), int(inp["home_team_id"]), int(inp["away_team_id"]),
                h2h_rows=list(inp["h2h_rows"]), league_stats=inp["league_stats"], league_rows=inp["league_rows"],
                team_features=features, params=cfg,
            )
            if not pred:
                continue
            item = score_one(pred, int(inp["home_goals"]), int(inp["away_goals"]))
            item["match_id"] = int(inp["match_id"])
            item["scheduled_at"] = inp["scheduled_at"]
            scored.append(item)
        return scored
    finally:
        sp.reset_signal_switches()
        sp.reset_rating_engine()


def paired_difference_ci(reference: Sequence[Mapping[str, Any]], variant: Sequence[Mapping[str, Any]],
                         metric: str = "brier") -> Dict[str, Any]:
    """Párový rozdíl metriky variant-proti-referenci na společných zápasech + 95 % CI."""
    ref_map = {int(it["match_id"]): float(it[metric]) for it in reference if it.get("match_id") is not None}
    diffs = [float(it[metric]) - ref_map[int(it["match_id"])]
             for it in variant if it.get("match_id") is not None and int(it["match_id"]) in ref_map]
    n = len(diffs)
    if n == 0:
        return {"n": 0}
    mean = sum(diffs) / n
    if n > 1:
        variance = sum((d - mean) ** 2 for d in diffs) / (n - 1)
        se = math.sqrt(max(variance, 0.0) / n)
    else:
        se = None
    ci = [round(mean - 1.96 * se, 5), round(mean + 1.96 * se, 5)] if se is not None else None
    return {"n": n, "mean_diff": round(mean, 5), "ci95": ci}


def ablation_report(db_path: str, competition: Optional[str] = None, min_history: int = 5,
                    dev_fraction: float = TRAIN_FRACTION, valid_fraction: float = VALID_FRACTION,
                    config_path: str = "config/model_params.yaml",
                    variants: Optional[Mapping[str, Mapping[str, bool]]] = None) -> Dict[str, Any]:
    """Ablační backtest signálů nedávné formy na společných zápasech.

    Stejné zápasy, stejné časové hranice a stejná nastavení pro všechny varianty;
    produkční výchozí (config/model_params.yaml + všechny signály) zůstává referencí.
    Výběr varianty se čte z validační části; test slouží jen k závěrečnému hlášení.
    """
    inputs = build_inputs(db_path, competition, min_history)
    dev, valid, test = time_split(inputs, dev_fraction, valid_fraction)
    tuned = load_tuned_params(config_path)
    variant_map = dict(variants if variants is not None else ABLATION_VARIANTS)

    results: Dict[str, Any] = {}
    reference_test: List[Dict[str, Any]] = []
    for name, switches in variant_map.items():
        segments: Dict[str, List[Dict[str, Any]]] = {}
        for segment, group in (("dev", dev), ("valid", valid), ("test", test)):
            segments[segment] = _score_ablation_inputs(group, db_path, competition, switches)
        if name == "reference":
            reference_test = segments["test"]
        clean_switches = {k: v for k, v in (switches or {}).items() if k in ("recency_weighting", "xg_elo")}
        results[name] = {
            "switches": {**{key: True for key in ("recency_weighting", "xg_elo")}, **clean_switches},
            "rating_engine": str((switches or {}).get("rating_engine", "heuristic")),
            "dev": summarize(segments["dev"]),
            "valid": summarize(segments["valid"]),
            "test": summarize(segments["test"]),
            "paired_vs_reference_test": None,
        }
    for name, data in results.items():
        if name == "reference" or not data["test"].get("n"):
            continue
        variant_items = _score_ablation_inputs(test, db_path, competition, variant_map[name])
        data["paired_vs_reference_test"] = paired_difference_ci(reference_test, variant_items)

    eligible = {name: data for name, data in results.items() if data["valid"].get("n", 0) > 0}
    selected = min(eligible, key=lambda name: (round(eligible[name]["valid"].get("brier", float("inf")), 6), name)) if eligible else None
    return {
        "cutoff": "kickoff (jen informace dostupné před výkopem, včetně ratingů, ligových průměrů a xG)",
        "tuned_params_used": bool(tuned),
        "n_total": len(inputs), "n_dev": len(dev), "n_valid": len(valid), "n_test": len(test),
        "periods": {"dev": _period(dev), "valid": _period(valid), "test": _period(test)},
        "variants": results,
        "selected_by_validation": selected,
        "note": (
            "Výběr podle validační části; testovací úsek slouží jen k závěrečnému srovnání. "
            "Malé nebo nejisté rozdíly nejsou důkazem zlepšení."
        ),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Backtest a kalibrace modelu přesného skóre")
    parser.add_argument("--db", default="database/football.db")
    parser.add_argument("--competition", default=None, help="Název soutěže (výchozí: všechny)")
    parser.add_argument("--min-history", type=int, default=5, help="Min. předchozích zápasů obou týmů")
    parser.add_argument("--tune", action="store_true", help="Prohledat mřížku parametrů (holdout 30 %%)")
    parser.add_argument("--tune-extended", action="store_true",
                        help="Po základní mřížce doladí RATING_SHRINK/RATING_MIN/RATING_MAX (implikuje --tune)")
    parser.add_argument("--write-config", action="store_true", help="Zapsat config/model_params.yaml (jen při zlepšení)")
    parser.add_argument("--report", default="docs/backtest_report.json")
    parser.add_argument("--config-path", default="config/model_params.yaml")
    parser.add_argument("--validate-xg-weight", action="store_true",
                        help="Porovnat v\u00e1hu g\u00f3ly/xG (pouze g\u00f3ly, blend, pouze xG) na valida\u010dn\u00ed \u010d\u00e1sti; test z\u016fst\u00e1v\u00e1 nedot\u010den\u00fd")
    parser.add_argument("--ablation", action="store_true",
                        help="Abla\u010dn\u00ed backtest sign\u00e1l\u016f ned\u00e1vn\u00e9 formy (reference, j\u00e1dro, +/− jeden sign\u00e1l)")
    parser.add_argument("--fit-calibration", action="store_true",
                        help="Fitovat Platt kalibr\u00e1tor z \u017eiv\u00fdch out-of-sample predikc\u00ed (config jen p\u0159i potvrzen\u00e9m p\u0159\u00ednosu)")
    parser.add_argument("--calibration-path", default="config/calibration_params.json")
    args = parser.parse_args(argv)

    inputs = build_inputs(args.db, args.competition, args.min_history)
    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_version": ExactScorePredictor.MODEL_VERSION,
        "dataset": xg_dataset_version(args.db),
        "competition": args.competition,
        "matches_evaluated": len(inputs),
        "default_params": evaluate(inputs),
    }
    report["walk_forward"] = walk_forward_report(
        args.db, args.competition, args.min_history, config_path=args.config_path)
    print(f"Backtest {ExactScorePredictor.MODEL_VERSION}: {len(inputs)} zápasů")
    report["live_feedback"] = live_feedback_summary(args.db)
    report["retune_hint"] = retune_hint(len(inputs), args.config_path)
    if report["retune_hint"]["recommended"]:
        print(f"  Doporučené nové ladnění: {report['retune_hint']['note']}")
    live = report["live_feedback"]
    if live.get("count"):
        print(f"  Živé predikce: {live['count']} vyhodnocených, 1-X-2 {live['accuracy_1x2']*100:.1f} %, Brier {live['brier']:.4f}")
    base = report["default_params"]
    if base.get("n"):
        print(f"  1-X-2: {base['accuracy_1x2']*100:.1f} % (vždy domácí: {base['baseline_accuracy_home_always']*100:.1f} %) | "
              f"Brier {base['brier']} (klimatologie {base['baseline_brier']}, skill {base['brier_skill']}) | "
              f"přesné skóre {base['exact_score_hit']*100:.1f} % | MAE gólů {base['goals_mae']}")
    if args.ablation:
        abl = ablation_report(args.db, args.competition, args.min_history, config_path=args.config_path)
        report["ablation"] = abl
        print("  Ablace sign\u00e1l\u016f (Brier na dev/valid/test, rozd\u00edl oproti referenci na testu):")
        for name, data in abl["variants"].items():
            paired = data.get("paired_vs_reference_test") or {}
            print(f"    {name}: n={data['test'].get('n', 0)} "
                  f"dev {data['dev'].get('brier')} / valid {data['valid'].get('brier')} / test {data['test'].get('brier')}"
                  + (f" | \u0394Brier {paired.get('mean_diff')} CI95 {paired.get('ci95')}" if paired.get("n") else ""))
        print(f"  Vybr\u00e1no podle validace: {abl['selected_by_validation']}")
    if args.fit_calibration:
        from app.statistics.calibration import fit_calibration_artifact
        fit = fit_calibration_artifact(args.db, config_path=args.calibration_path,
                                       model_version=ExactScorePredictor.MODEL_VERSION)
        report["calibration_fit"] = fit
        state = "zaps\u00e1n" if fit.get("confirmed") else "nezaps\u00e1n"
        print(f"  Kalibrace: fit {fit.get('n_fit', 0)} / validace {fit.get('n_valid', 0)}, "
              f"config {state} {fit.get('note', '')}")
    if args.validate_xg_weight:
        xgval = validate_xg_weight(inputs)
        report["xg_weight_validation"] = xgval
        print(f"  Validace v\u00e1hy xG: vybr\u00e1no {xgval['selected']} (XG_WEIGHT={xgval['selected_xg_weight']}), "
              f"doporu\u010deno: {xgval['recommended']} {xgval.get('note', '')}")
        for name, data in xgval["variants"].items():
            valid = data["valid"]
            print(f"    {name} (w={data['xg_weight']}): validace n={valid.get('n', 0)}, "
                  f"Brier {valid.get('brier')}, log loss {valid.get('log_loss')}")
    wf = report["walk_forward"]
    if wf.get("n_test"):
        period = wf["periods"]["test"]
        print(f"  Walk-forward test: {wf['n_test']} z\u00e1pas\u016f ({period['from']} \u2013 {period['to']}), "
              f"Brier {wf['model']['test'].get('brier')} vs. roz\u0161i\u0159uj\u00edc\u00ed baseline "
              f"{wf['baseline_expanding_league'].get('brier')}")
    if args.tune or args.tune_extended:
        tuning = tune(inputs, extended=args.tune_extended)
        report["tuning"] = tuning
        print(f"  Ladění: train {tuning['n_train']} / validace {tuning['n_valid']} / test {tuning['n_holdout']}, "
              f"doporučeno: {tuning['recommended']} {tuning.get('note', '')}")
        if tuning.get("best_params"):
            print(f"  Nejlepší parametry: {tuning['best_params']}")
        if args.write_config:
            written = write_config(args.config_path, tuning, args.competition)
            report["config_written"] = written
            print(f"  Konfigurace {'zapsána: ' + args.config_path if written else 'nezapsána (bez potvrzeného zlepšení)'}")
            if written:
                # Report i doporučení musí odpovídat právě zapsanému configu (dřív zůstalo „81 nových zápasů“).
                report["retune_hint"] = retune_hint(len(inputs), args.config_path)
                print(f"  Stav ladnění po zápisu: {report['retune_hint']['note']}")
    os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(f"  Report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
