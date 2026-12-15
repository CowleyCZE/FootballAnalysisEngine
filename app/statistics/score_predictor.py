"""Explainable exact-score prediction with form, venue, xG, H2H and context.

The predictor is deterministic and does not fabricate missing team facts. If a
team's history is absent it falls back to a clearly labelled league prior
(derived from the supplied rows when possible). All optional context values are
bounded and reported in ``factors``.

Model: independent Poisson goals with a Dixon-Coles low-score correction.
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from app.statistics.calibration import PlattCalibrator
from app.statistics.form import FormEngine
from app.statistics.team_rating import compute_dc_mle_ratings, compute_xg_team_ratings


# Rozsahy laditelných parametrů (TODO 11.10 bod 2); chrání model před absurdními hodnotami.
TUNABLE_BOUNDS = {
    "DC_RHO": (-0.25, 0.05),
    "DRAW_INFLATION": (0.85, 1.35),
    "PRIOR_WEIGHT": (0.5, 4.0),
    "FORM_DECAY": (0.02, 0.40),
    "XG_WEIGHT": (0.0, 1.0),
    "HOME_ADV_SPLIT": (0.95, 1.15),
    "HOME_ADV_NO_SPLIT": (1.00, 1.20),
    "RATING_SHRINK": (1.0, 15.0),
    "RATING_MIN": (0.40, 0.90),
    "RATING_MAX": (1.20, 2.00),
}


@dataclass(frozen=True)
class ModelParams:
    """Neměnná konfigurace laditelných parametrů prediktoru (TODO audit bod 2).

    Instance se předává výhradně přes `predict(params=...)`; třídní atributy
    `ExactScorePredictor` se nikdy nemutují, takže souběžné požadavky (FastAPI,
    workery, backtest) se parametry nemohou navzájem přepisovat.
    """

    DC_RHO: float = -0.08
    DRAW_INFLATION: float = 1.0
    PRIOR_WEIGHT: float = 1.5
    FORM_DECAY: float = 0.14
    XG_WEIGHT: float = 0.35
    HOME_ADV_SPLIT: float = 1.03
    HOME_ADV_NO_SPLIT: float = 1.08
    RATING_SHRINK: float = 5.0
    RATING_MIN: float = 0.6
    RATING_MAX: float = 1.6

    @classmethod
    def resolve(cls, overrides: Optional[Mapping[str, Any]] = None,
                base: Optional["ModelParams"] = None) -> "ModelParams":
        """Sestaví konfiguraci z výchozích hodnot (nebo `base`) + validovaných přepisů."""
        start = base if base is not None else cls()
        values = {f.name: getattr(start, f.name) for f in dataclasses.fields(cls)}
        for key, value in (overrides or {}).items():
            bounds = TUNABLE_BOUNDS.get(key)
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if bounds is None or not math.isfinite(number) or not (bounds[0] <= number <= bounds[1]):
                continue
            values[key] = number
        return cls(**values)

    def as_dict(self) -> Dict[str, float]:
        return {f.name: getattr(self, f.name) for f in dataclasses.fields(self)}

    def tuned(self) -> Dict[str, float]:
        """Odchylky od výchozích hodnot (pro report a příznak `+tuned`)."""
        defaults = ModelParams()
        return {f.name: getattr(self, f.name) for f in dataclasses.fields(self)
                if getattr(self, f.name) != getattr(defaults, f.name)}


class ExactScorePredictor:
    MODEL_VERSION = "poisson-dc-context-v8"
    MAX_GOALS = 7
    DC_RHO = -0.08  # Dixon-Coles dependence for 0-0 / 1-0 / 0-1 / 1-1
    DRAW_INFLATION = 1.0  # korekce remíz (1.0 = vypnuto; >1.0 zvyšuje pravděpodobnost remíz)
    PRIOR_WEIGHT = 1.5
    DEFAULT_LEAGUE_MEAN = 1.30
    XG_WEIGHT = 0.35  # podíl xG ve spojení s góly, pokud jsou dostupné oba údaje
    MIN_LEAGUE_MATCHES = 5  # minimální počet zápasů soutěže pro použití ligového průměru
    RATING_ITERATIONS = 3  # kroky iterativní normalizace síly soupeřů
    RATING_SHRINK = 5.0  # pseudo-zápasy shrinkage k 1,0
    RATING_MIN = 0.6  # dolní mez relativní síly útoku/obrany (TODO 11.19: laditelné)
    RATING_MAX = 1.6  # horní mez
    RATING_BOUNDS = (RATING_MIN, RATING_MAX)  # zachováno kvůli zpětné kompatibilitě; používá se RATING_MIN/MAX
    FORM_DECAY = 0.14  # exponenciální úbytek váhy starších zápasů (váha = exp(-FORM_DECAY * pořadí))
    HOME_ADV_SPLIT = 1.03  # domácí výhoda, když už je zahrnutá v domácích/venkovních rozděleních
    HOME_ADV_NO_SPLIT = 1.08  # domácí výhoda bez rozdělení domácí/venku
    OUTCOME_CONSISTENT_TIP = True  # tip skóre leží uvnitř nejpravděpodobnějšího výsledku 1-X-2 (TODO 11.32)

    # Zachováno kvůli zpětné kompatibilitě (reporty, backtest); jediný zdroj konfigurace je ModelParams.
    TUNABLE_BOUNDS = TUNABLE_BOUNDS
    _DEFAULT_PARAMS = {
        "DC_RHO": -0.08, "DRAW_INFLATION": 1.0, "PRIOR_WEIGHT": 1.5, "FORM_DECAY": 0.14, "XG_WEIGHT": 0.35,
        "HOME_ADV_SPLIT": 1.03, "HOME_ADV_NO_SPLIT": 1.08,
        "RATING_SHRINK": 5.0, "RATING_MIN": 0.6, "RATING_MAX": 1.6,
    }

    @classmethod
    def _resolve_params(cls, params: Optional[Union[Mapping[str, Any], ModelParams]] = None) -> Tuple[Dict[str, float], Dict[str, float]]:
        """Vrátí konfiguraci jako dict + odchylky od výchozích hodnot, bez mutace třídních atributů."""
        if isinstance(params, ModelParams):
            cfg_obj = params
        else:
            merged: Dict[str, Any] = dict(_ACTIVE_OVERRIDES)
            merged.update(params or {})
            cfg_obj = ModelParams.resolve(merged)
        return cfg_obj.as_dict(), cfg_obj.tuned()

    @classmethod
    def opponent_ratings(cls, league_rows: Optional[List[Mapping[str, Any]]],
                         league_mean: float,
                         *,
                         rating_min: Optional[float] = None,
                         rating_max: Optional[float] = None,
                         rating_shrink: Optional[float] = None) -> Dict[int, Tuple[float, float]]:
        """Relativní útok/obrana týmů vzhledem k lize (1,0 = průměr; obrana >1 = dostává víc gólů).

        Iterativní normalizace na kvalitu soupeřů, shrinkage k 1,0. Prázdný výsledek bez dat.
        """
        games: Dict[int, List[Tuple[int, float, float]]] = {}
        for r in league_rows or []:
            if r.get("home_goals") is None or r.get("away_goals") is None:
                continue
            h, a = int(r["home_team_id"]), int(r["away_team_id"])
            hg, ag = float(r["home_goals"]), float(r["away_goals"])
            games.setdefault(h, []).append((a, hg, ag))
            games.setdefault(a, []).append((h, ag, hg))
        if not games or league_mean <= 0:
            return {}
        lo = cls.RATING_MIN if rating_min is None else rating_min
        hi = cls.RATING_MAX if rating_max is None else rating_max
        shrink = cls.RATING_SHRINK if rating_shrink is None else rating_shrink
        atk = {t: 1.0 for t in games}
        dfn = {t: 1.0 for t in games}
        for _ in range(cls.RATING_ITERATIONS):
            new_atk, new_dfn = {}, {}
            for t, gl in games.items():
                n = len(gl)
                scored = sum(gf / dfn[o] for o, gf, _ in gl) / n / league_mean
                conceded = sum(ga / atk[o] for o, _, ga in gl) / n / league_mean
                new_atk[t] = max(lo, min(hi, (n * scored + shrink) / (n + shrink)))
                new_dfn[t] = max(lo, min(hi, (n * conceded + shrink) / (n + shrink)))
            atk, dfn = new_atk, new_dfn
        return {t: (atk[t], dfn[t]) for t in games}

    @staticmethod
    def _scale_grid_sectors(grid: Dict[Tuple[int, int], float], p_home: float, p_draw: float, p_away: float) -> Dict[Tuple[int, int], float]:
        """Škáluje sektory matice skóre tak, aby jejich součty odpovídaly kalibrovaným 1X2 pravděpodobnostem."""
        raw_home = sum(v for (h, a), v in grid.items() if h > a)
        raw_draw = sum(v for (h, a), v in grid.items() if h == a)
        raw_away = sum(v for (h, a), v in grid.items() if h < a)
        if min(raw_home, raw_draw, raw_away) <= 0:
            return grid
        return {
            (h, a): (v * p_home / raw_home if h > a else v * p_draw / raw_draw if h == a else v * p_away / raw_away)
            for (h, a), v in grid.items()
        }

    @staticmethod
    def _weighted_mean(values: List[float], prior_mean: float = 1.25,
                       prior_weight: float = 1.5,
                       form_decay: Optional[float] = None) -> Optional[float]:
        values = [float(v) for v in values if v is not None and math.isfinite(float(v))]
        if not values:
            return None
        decay = ExactScorePredictor.FORM_DECAY if form_decay is None else form_decay
        weights = [math.exp(-decay * i) for i in range(len(values))]
        return (sum(v * w for v, w in zip(values, weights)) + prior_mean * prior_weight) / (sum(weights) + prior_weight)

    @classmethod
    def _team_value(cls, row: Mapping[str, Any], team_id: int,
                    ratings: Optional[Mapping[int, Tuple[float, float]]] = None,
                    xg_weight: Optional[float] = None) -> Optional[Tuple[float, float]]:
        is_home = int(row["home_team_id"]) == int(team_id)
        goals = row.get("home_goals" if is_home else "away_goals")
        against = row.get("away_goals" if is_home else "home_goals")
        xg = row.get("home_xg" if is_home else "away_xg")
        xga = row.get("home_xga" if is_home else "away_xga")
        # Neodehraný či odložený zápas bez gólů i xG nelze použít – jinak by float(None) spadl.
        if goals is None and xg is None:
            return None
        if against is None and xga is None:
            return None
        # Blend observed goals with xG, but use the available series when one is absent.
        xg_w = cls.XG_WEIGHT if xg_weight is None else xg_weight
        goal_weight = 1.0 - xg_w
        attack = goal_weight * float(goals) + xg_w * float(xg) if goals is not None and xg is not None else (float(xg) if xg is not None else float(goals))
        defence = goal_weight * float(against) + xg_w * float(xga) if against is not None and xga is not None else (float(xga) if xga is not None else float(against))
        if ratings:
            opp = int(row["away_team_id"] if is_home else row["home_team_id"])
            opp_atk, opp_def = ratings.get(opp, (1.0, 1.0))
            # Góly proti silné obraně mají větší váhu a naopak.
            attack /= max(0.1, opp_def)
            defence /= max(0.1, opp_atk)
        return attack, defence

    @staticmethod
    def _bounded(value: Any, low: float, high: float, default: float) -> float:
        try:
            value = float(value)
            return max(low, min(high, value)) if math.isfinite(value) else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _central_interval(probs: Sequence[float], coverage: float = 0.8) -> List[int]:
        """Nejuží interval kolem modu s kumulativní hmotností alespoň `coverage`."""
        lo = hi = max(range(len(probs)), key=lambda i: probs[i])
        total = probs[lo]
        while total < coverage and (lo > 0 or hi < len(probs) - 1):
            left = probs[lo - 1] if lo > 0 else -1.0
            right = probs[hi + 1] if hi < len(probs) - 1 else -1.0
            if right >= left:
                hi += 1
                total += probs[hi]
            else:
                lo -= 1
                total += probs[lo]
        return [lo, hi]

    @staticmethod
    def _chronological(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Newest first so recency weights match real time, not list position."""
        return sorted(rows, key=lambda r: str(r.get("scheduled_at") or ""), reverse=True)

    @classmethod
    def _team_rates(cls, rows: List[Dict[str, Any]], team_id: int, venue: str,
                    prior_mean: float = 1.30,
                    ratings: Optional[Mapping[int, Tuple[float, float]]] = None,
                    *,
                    prior_weight: Optional[float] = None,
                    form_decay: Optional[float] = None,
                    xg_weight: Optional[float] = None) -> Optional[Tuple[float, float, int, bool]]:
        rows = cls._chronological(rows)
        all_rows = [r for r in rows if int(r.get("home_team_id")) == team_id or int(r.get("away_team_id")) == team_id]
        if not all_rows:
            return None
        pw = cls.PRIOR_WEIGHT if prior_weight is None else prior_weight
        # Neodehrané zápasy (bez gólů i xG) se striktně vyřadí, aby neporušily vážený průměr.
        all_values = [v for v in (cls._team_value(r, team_id, ratings, xg_weight=xg_weight) for r in all_rows) if v is not None]
        if not all_values:
            return None
        all_attack = cls._weighted_mean([v[0] for v in all_values], prior_mean, pw, form_decay=form_decay)
        all_defence = cls._weighted_mean([v[1] for v in all_values], prior_mean, pw, form_decay=form_decay)
        # Venue split is useful only with enough observations; otherwise shrink toward all matches.
        usable_venue = [r for r in all_rows if (venue == "home" and int(r.get("home_team_id")) == team_id) or (venue == "away" and int(r.get("away_team_id")) == team_id)]
        usable_venue = [r for r in usable_venue if cls._team_value(r, team_id, ratings, xg_weight=xg_weight) is not None]
        split_used = len(usable_venue) >= 3
        if split_used:
            split_values = [cls._team_value(r, team_id, ratings, xg_weight=xg_weight) for r in usable_venue]
            split_attack = cls._weighted_mean([v[0] for v in split_values], prior_mean, pw, form_decay=form_decay)
            split_defence = cls._weighted_mean([v[1] for v in split_values], prior_mean, pw, form_decay=form_decay)
            attack = 0.70 * split_attack + 0.30 * all_attack
            defence = 0.70 * split_defence + 0.30 * all_defence
        else:
            attack, defence = all_attack, all_defence
        return attack, defence, len(all_values), split_used

    @classmethod
    def predict(
        cls,
        rows: List[Dict[str, Any]],
        home_team_id: int,
        away_team_id: int,
        *,
        h2h_rows: Optional[List[Dict[str, Any]]] = None,
        home_context: Optional[Mapping[str, Any]] = None,
        away_context: Optional[Mapping[str, Any]] = None,
        match_context: Optional[Mapping[str, Any]] = None,
        league_stats: Optional[Mapping[str, Any]] = None,
        league_rows: Optional[List[Mapping[str, Any]]] = None,
        home_xg_rates: Optional[Mapping[str, Any]] = None,
        away_xg_rates: Optional[Mapping[str, Any]] = None,
        team_features: Optional[Mapping[str, Mapping[str, Any]]] = None,
        params: Optional[Mapping[str, Any]] = None,
        calibrator: Optional[PlattCalibrator] = None,
    ) -> Optional[Dict[str, Any]]:
        cfg, tuned = cls._resolve_params(params)
        # Ablační přepínače signálů (výchozí vše True = produkční chování).
        switches = get_signal_switches()
        if not switches.get("recency_weighting", True):
            cfg = {**cfg, "FORM_DECAY": 0.0}
        league_matches = int((league_stats or {}).get("matches") or 0)
        league_mean_in = (league_stats or {}).get("mean")
        goals_seen = [float(r[k]) for r in rows for k in ("home_goals", "away_goals") if r.get(k) is not None]
        if league_mean_in is not None and league_matches >= cls.MIN_LEAGUE_MATCHES:
            league_mean = float(league_mean_in)
            league_source = "league"
        elif len(goals_seen) >= 10:
            league_mean = sum(goals_seen) / len(goals_seen)
            league_source = "team_rows"
        else:
            league_mean = cls.DEFAULT_LEAGUE_MEAN
            league_source = "default"
        league_mean = max(0.8, min(2.0, league_mean))

        ratings: Dict[int, Tuple[float, float]] = {}
        xg_ratings_used = False
        # Rating engine: výchozí "heuristic" = produkční chování (xG heuristika / iterativní góly).
        # "dc_mle" je experimentální časově vážený Dixon-Coles MLE (TODO Přesnost tipů - opponent_ratings);
        # nemá-li dost dat pro oba týmy, padá zpět na produkční řetězec.
        if league_rows and len(league_rows) >= cls.MIN_LEAGUE_MATCHES:
            dc_ratings: Dict[int, Tuple[float, float]] = {}
            if get_rating_engine() == "dc_mle":
                dc_ratings = compute_dc_mle_ratings(
                    league_rows,
                    league_mean,
                    rating_min=cfg["RATING_MIN"],
                    rating_max=cfg["RATING_MAX"],
                    shrink=cfg["RATING_SHRINK"],
                )
            if dc_ratings and home_team_id in dc_ratings and away_team_id in dc_ratings:
                ratings = dc_ratings
            else:
                xg_ratings = compute_xg_team_ratings(
                    league_rows,
                    league_mean,
                    iterations=cls.RATING_ITERATIONS,
                    shrink=cfg["RATING_SHRINK"],
                    rating_min=cfg["RATING_MIN"],
                    rating_max=cfg["RATING_MAX"],
                )
                if xg_ratings and home_team_id in xg_ratings and away_team_id in xg_ratings:
                    ratings = xg_ratings
                    xg_ratings_used = True
                else:
                    ratings = cls.opponent_ratings(
                        league_rows,
                        league_mean,
                        rating_min=cfg["RATING_MIN"],
                        rating_max=cfg["RATING_MAX"],
                        rating_shrink=cfg["RATING_SHRINK"],
                    )
        home_rates = cls._team_rates(
            rows, home_team_id, "home", league_mean, ratings or None,
            prior_weight=cfg["PRIOR_WEIGHT"], form_decay=cfg["FORM_DECAY"], xg_weight=cfg["XG_WEIGHT"],
        )
        away_rates = cls._team_rates(
            rows, away_team_id, "away", league_mean, ratings or None,
            prior_weight=cfg["PRIOR_WEIGHT"], form_decay=cfg["FORM_DECAY"], xg_weight=cfg["XG_WEIGHT"],
        )
        prior_only = home_rates is None or away_rates is None
        if home_rates is None:
            home_attack, home_defence, home_n, home_split = league_mean * 1.08, league_mean * 0.96, 0, False
        else:
            home_attack, home_defence, home_n, home_split = home_rates
        if away_rates is None:
            away_attack, away_defence, away_n, away_split = league_mean * 0.88, league_mean * 1.00, 0, False
        else:
            away_attack, away_defence, away_n, away_split = away_rates

        # EWMA forma (xGD, GD, body, venue split, síla soupeře) — jen informativní faktor.
        # Multiplikátor byl odstraněn z produkce (rozhodnutí uživatele A, 15. 12. 2026):
        # ablace na 654 zápasech ukázala měřitelný přínos ≈ 0 (párový ΔBrier −0.00009,
        # CI95 [−0.0033, +0.0031]) a redundanci s FORM_DECAY v _team_rates.
        home_ewma_form = FormEngine.calculate_ewma_form(rows, home_team_id, venue="home", ratings=ratings or None)
        away_ewma_form = FormEngine.calculate_ewma_form(rows, away_team_id, venue="away", ratings=ratings or None)

        xg_used: Dict[str, Any] = {}
        home_values = [home_attack, home_defence]
        away_values = [away_attack, away_defence]
        history_xg_counts = {
            "home": sum(1 for r in rows
                        if int(r.get("home_team_id", -1)) == int(home_team_id)
                        or int(r.get("away_team_id", -1)) == int(home_team_id)
                        if (r.get("home_xg") if int(r.get("home_team_id", -1)) == int(home_team_id) else r.get("away_xg")) is not None),
            "away": sum(1 for r in rows
                        if int(r.get("home_team_id", -1)) == int(away_team_id)
                        or int(r.get("away_team_id", -1)) == int(away_team_id)
                        if (r.get("home_xg") if int(r.get("home_team_id", -1)) == int(away_team_id) else r.get("away_xg")) is not None),
        }
        for side, supplied, values in (
            ("home", home_xg_rates, home_values),
            ("away", away_xg_rates, away_values),
        ):
            if not supplied or history_xg_counts[side] >= 3:
                continue
            try:
                attack_xg = float(supplied["attack"])
                defence_xg = float(supplied["defence"])
                n_xg = max(0, int(supplied.get("sample_size") or 0))
                if not all(math.isfinite(v) and 0 <= v <= 8 for v in (attack_xg, defence_xg)):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            weight = min(0.60, n_xg / (n_xg + 5.0)) if n_xg else 0.25
            values[0] = (1 - weight) * values[0] + weight * attack_xg
            values[1] = (1 - weight) * values[1] + weight * defence_xg
            xg_used[side] = {"source": supplied.get("source", "unknown"),
                             "sample_size": n_xg, "weight": round(weight, 3),
                             "venue_split_used": bool(supplied.get("venue_split_used"))}
        home_attack, home_defence = home_values
        away_attack, away_defence = away_values
        feature_adjustments: Dict[str, Any] = {}
        for side, values, feature in (
            ("home", home_values, (team_features or {}).get("home", {})),
            ("away", away_values, (team_features or {}).get("away", {})),
        ):
            if int(feature.get("npxg_sample_size") or 0) >= 3:
                attack = feature.get("npxg_for_ewma")
                defence = feature.get("npxg_against_ewma")
                if attack is not None and defence is not None:
                    values[0] = 0.75 * values[0] + 0.25 * float(attack)
                    values[1] = 0.75 * values[1] + 0.25 * float(defence)
                    feature_adjustments.setdefault(side, {})["npxg_ewma_weight"] = 0.25
            if int(feature.get("game_state_adj_sample_size") or 0) >= 3:
                attack = feature.get("game_state_adj_xg_for_ewma")
                defence = feature.get("game_state_adj_xg_against_ewma")
                if attack is not None and defence is not None:
                    values[0] = 0.80 * values[0] + 0.20 * float(attack)
                    values[1] = 0.80 * values[1] + 0.20 * float(defence)
                    feature_adjustments.setdefault(side, {})["game_state_adjusted_xg_weight"] = 0.20
            elo = feature.get("xg_elo")
            if switches.get("xg_elo", True) and elo is not None and int(feature.get("xg_elo_sample_size") or 0) >= 3:
                multiplier = max(0.90, min(1.10, 10.0 ** ((float(elo) - 1500.0) / 1200.0)))
                values[0] *= multiplier
                values[1] /= multiplier
                feature_adjustments.setdefault(side, {})["xg_elo_multiplier"] = round(multiplier, 4)
        home_attack, home_defence = home_values
        away_attack, away_defence = away_values
        factors: Dict[str, Any] = {
            "home_history_matches": home_n,
            "away_history_matches": away_n,
            "venue_split_used": home_split and away_split,
            "league_mean_goals": round(league_mean, 3),
            "league_mean_source": league_source,
            "league_matches": league_matches,
            "opponent_adjusted": bool(ratings),
            "xg_ratings_used": xg_ratings_used,
            "ewma_form": {"home": home_ewma_form, "away": away_ewma_form},
            "h2h_matches": 0,
            "prior_only": prior_only,
            "historical_xg_matches": history_xg_counts,
        }
        if xg_used:
            factors["imported_xg"] = xg_used
        if team_features:
            factors["team_features"] = {
                side: {key: (round(float(value), 4) if isinstance(value, (int, float)) and value is not None else value)
                       for key, value in feature.items()}
                for side, feature in team_features.items()
            }
            if feature_adjustments:
                factors["team_feature_adjustments"] = feature_adjustments
        if tuned:
            factors["tuned_params"] = dict(tuned)

        h2h = cls._chronological(h2h_rows or [])
        h2h_values = []
        for row in h2h:
            if row.get("home_goals") is not None and row.get("away_goals") is not None:
                if int(row.get("home_team_id")) == int(home_team_id):
                    h2h_values.append((float(row["home_goals"]), float(row["away_goals"])))
                elif int(row.get("away_team_id")) == int(home_team_id):
                    h2h_values.append((float(row["away_goals"]), float(row["home_goals"])))
        if h2h_values:
            h2h_home = cls._weighted_mean([v[0] for v in h2h_values], prior_mean=home_attack, prior_weight=0, form_decay=cfg["FORM_DECAY"])
            h2h_away = cls._weighted_mean([v[1] for v in h2h_values], prior_mean=away_attack, prior_weight=0, form_decay=cfg["FORM_DECAY"])
            h2h_weight = min(0.15, 0.05 * len(h2h_values))
            home_attack = (1 - h2h_weight) * home_attack + h2h_weight * h2h_home
            away_attack = (1 - h2h_weight) * away_attack + h2h_weight * h2h_away
            away_defence = (1 - h2h_weight) * away_defence + h2h_weight * h2h_home
            home_defence = (1 - h2h_weight) * home_defence + h2h_weight * h2h_away
            factors["h2h_matches"] = len(h2h_values)
            factors["h2h_weight"] = round(h2h_weight, 3)

        home_context = home_context or {}
        away_context = away_context or {}
        match_context = match_context or {}
        home_att_mult = cls._bounded(home_context.get("attack_multiplier"), 0.70, 1.30, 1.0)
        away_att_mult = cls._bounded(away_context.get("attack_multiplier"), 0.70, 1.30, 1.0)
        home_def_mult = cls._bounded(home_context.get("defence_multiplier"), 0.70, 1.30, 1.0)
        away_def_mult = cls._bounded(away_context.get("defence_multiplier"), 0.70, 1.30, 1.0)
        home_attack *= home_att_mult
        away_attack *= away_att_mult
        home_defence *= home_def_mult
        away_defence *= away_def_mult
        if (home_att_mult, home_def_mult, away_att_mult, away_def_mult) != (1.0, 1.0, 1.0, 1.0):
            factors["context_multipliers"] = {
                "home_attack": round(home_att_mult, 4), "home_defence": round(home_def_mult, 4),
                "away_attack": round(away_att_mult, 4), "away_defence": round(away_def_mult, 4),
                "home_absences": int(home_context.get("absences_counted") or 0),
                "away_absences": int(away_context.get("absences_counted") or 0),
            }
        home_fatigue = cls._bounded(home_context.get("fatigue"), 0.0, 1.0, 0.0)
        away_fatigue = cls._bounded(away_context.get("fatigue"), 0.0, 1.0, 0.0)
        home_motivation = cls._bounded(home_context.get("motivation"), 0.0, 1.0, 0.5)
        away_motivation = cls._bounded(away_context.get("motivation"), 0.0, 1.0, 0.5)
        home_attack *= 1.0 - 0.10 * home_fatigue
        home_defence *= 1.0 + 0.10 * home_fatigue
        away_attack *= 1.0 - 0.10 * away_fatigue
        away_defence *= 1.0 + 0.10 * away_fatigue
        home_attack *= 1.0 + 0.06 * (home_motivation - 0.5)
        home_defence *= 1.0 - 0.06 * (home_motivation - 0.5)
        away_attack *= 1.0 + 0.06 * (away_motivation - 0.5)
        away_defence *= 1.0 - 0.06 * (away_motivation - 0.5)
        rivalry = cls._bounded(match_context.get("rivalry"), 0.0, 1.0, 0.0)
        style = cls._bounded(match_context.get("style_goal_factor"), 0.85, 1.15, 1.0)
        context_goal_factor = (1.0 - 0.08 * rivalry) * style
        # Venue split je zabudovaný už v ratech kteréhokoli týmu – plná domácí výhoda jen bez splitu (jinak dvojité započtení).
        home_adv = cfg["HOME_ADV_SPLIT"] if (home_split or away_split) else cfg["HOME_ADV_NO_SPLIT"]
        lam_home = (home_attack * away_defence / league_mean) * home_adv * context_goal_factor
        lam_away = (away_attack * home_defence / league_mean) * context_goal_factor
        lam_home = max(0.05, min(5.0, lam_home))
        lam_away = max(0.05, min(5.0, lam_away))
        factors.update({"home_advantage": home_adv, "rivalry": rivalry, "context_goal_factor": round(context_goal_factor, 4), "home_fatigue": home_fatigue, "away_fatigue": away_fatigue, "home_motivation": home_motivation, "away_motivation": away_motivation})

        probs_h = [math.exp(-lam_home) * lam_home ** g / math.factorial(g) for g in range(cls.MAX_GOALS + 1)]
        probs_a = [math.exp(-lam_away) * lam_away ** g / math.factorial(g) for g in range(cls.MAX_GOALS + 1)]
        grid = {(h, a): probs_h[h] * probs_a[a] for h in range(cls.MAX_GOALS + 1) for a in range(cls.MAX_GOALS + 1)}
        rho = cfg["DC_RHO"]
        if rho < 0:
            rho = max(rho, -1.0 / max(lam_home, lam_away, 1.0))
        elif rho > 0:
            rho = min(rho, 1.0, 1.0 / max(lam_home * lam_away, 1e-9))
        grid[(0, 0)] *= max(0.0, 1.0 - lam_home * lam_away * rho)
        grid[(0, 1)] *= max(0.0, 1.0 + lam_home * rho)
        grid[(1, 0)] *= max(0.0, 1.0 + lam_away * rho)
        grid[(1, 1)] *= max(0.0, 1.0 - rho)
        draw_inflation = cfg["DRAW_INFLATION"]
        if draw_inflation != 1.0:
            for g in range(cls.MAX_GOALS + 1):
                grid[(g, g)] *= draw_inflation
            factors["draw_inflation"] = round(draw_inflation, 4)
        norm = sum(grid.values())
        grid = {key: value / norm for key, value in grid.items()}
        modal = max(grid, key=grid.get)
        p_home = sum(p for (h, a), p in grid.items() if h > a)
        p_draw = sum(p for (h, a), p in grid.items() if h == a)
        p_away = sum(p for (h, a), p in grid.items() if h < a)
        if calibrator is not None:
            factors["raw_1x2_probabilities"] = {
                "home": round(p_home, 6),
                "draw": round(p_draw, 6),
                "away": round(p_away, 6),
            }
            p_home, p_draw, p_away = calibrator.calibrate(p_home, p_draw, p_away)
            factors["calibrated"] = True
            # Matice přesných skóre musí souhlasit s kalibrovanými 1X2 pravděpodobnostmi.
            scaled = cls._scale_grid_sectors(grid, p_home, p_draw, p_away)
            if scaled is not grid:
                grid = scaled
                factors["score_grid_calibrated"] = True
        favoured = max(("home", p_home), ("draw", p_draw), ("away", p_away), key=lambda item: item[1])[0]
        if cls.OUTCOME_CONSISTENT_TIP:
            in_outcome = {k: v for k, v in grid.items()
                          if (k[0] > k[1] if favoured == "home" else k[0] == k[1] if favoured == "draw" else k[0] < k[1])}
            best = max(in_outcome, key=in_outcome.get)
        else:
            best = modal
        factors["tip_outcome"] = favoured
        factors["modal_score"] = f"{modal[0]}-{modal[1]}"
        factors["tip_is_modal_score"] = best == modal
        factors["predicted_score_probability"] = round(grid[best], 8)
        factors["modal_score_probability"] = round(grid[modal], 8)
        factors["probability_calibration"] = "platt" if calibrator is not None else "none"

        # TODO bod 12: vzorek, pokrytí xG, chybějící metriky, prior-only a měřitelná nejistota.
        min_matches = min(home_n, away_n)
        relevant_rows = [
            r for r in rows
            if home_team_id in (int(r.get("home_team_id", -1)), int(r.get("away_team_id", -1)))
            or away_team_id in (int(r.get("home_team_id", -1)), int(r.get("away_team_id", -1)))
        ]
        times = sorted(str(r.get("scheduled_at") or "") for r in relevant_rows if r.get("scheduled_at"))
        if prior_only or min_matches == 0:
            sample_level = "none"
        elif min_matches < 5:
            sample_level = "small"
        elif min_matches < 10:
            sample_level = "limited"
        else:
            sample_level = "adequate"
        missing_metrics = []
        if min(history_xg_counts["home"], history_xg_counts["away"]) == 0:
            missing_metrics.append("xg_history")
        if not ratings:
            missing_metrics.append("opponent_ratings")
        if not factors.get("h2h_matches"):
            missing_metrics.append("head_to_head")
        if not (home_split and away_split):
            missing_metrics.append("venue_split")
        if league_source == "default":
            missing_metrics.append("league_stats")
        if prior_only or min_matches < 3:
            confidence = "low"
        elif sample_level != "adequate" or missing_metrics:
            confidence = "medium"
        else:
            confidence = "high"
        data_basis: Dict[str, Any] = {
            "sample": {
                "home_matches": home_n, "away_matches": away_n, "min_matches": min_matches,
                "period_from": times[0] if times else None,
                "period_to": times[-1] if times else None,
                "level": sample_level,
            },
            "xg_coverage": {
                "home_matches_with_xg": history_xg_counts["home"],
                "away_matches_with_xg": history_xg_counts["away"],
                "imported_xg_used": bool(xg_used),
                "sufficient_for_blend": min(history_xg_counts["home"], history_xg_counts["away"]) > 0,
            },
            "missing_metrics": missing_metrics,
            "prior_only": prior_only,
            "confidence": confidence,
        }
        marginal_home = [sum(p for (h, _a), p in grid.items() if h == g) for g in range(cls.MAX_GOALS + 1)]
        marginal_away = [sum(p for (_h, a), p in grid.items() if a == g) for g in range(cls.MAX_GOALS + 1)]
        interval_home = cls._central_interval(marginal_home)
        interval_away = cls._central_interval(marginal_away)
        sorted_probs = sorted((p_home, p_draw, p_away), reverse=True)
        if confidence == "low":
            uncertainty_note = (
                "Nízký vzorek: predikce vychází převážně z přioru, ne z reálných zápasů týmů; "
                "tip skóre není sebejistý bodový odhad."
            )
        elif confidence == "medium":
            uncertainty_note = "Střední vzorek nebo chybějící metriky: interpretujte tip s rezervou."
        else:
            uncertainty_note = None
        uncertainty: Dict[str, Any] = {
            "top_score_probability": round(grid[best], 8),
            "outcome_probability_margin": round(sorted_probs[0] - sorted_probs[1], 6),
            "goals_interval_80": {"home": interval_home, "away": interval_away},
            "note": uncertainty_note,
        }
        factors["data_basis"] = data_basis
        factors["uncertainty"] = uncertainty
        return {
            "model_version": cls.MODEL_VERSION + ("+tuned" if tuned else ""),
            "expected_home_goals": round(lam_home, 3), "expected_away_goals": round(lam_away, 3),
            "predicted_home_goals": best[0], "predicted_away_goals": best[1],
            "predicted_score_probability": round(grid[best], 8),
            "most_likely_score": f"{modal[0]}-{modal[1]}",
            "most_likely_score_probability": round(grid[modal], 8),
            "home_win_probability": round(p_home, 6),
            "draw_probability": round(p_draw, 6),
            "away_win_probability": round(p_away, 6),
            "score_probabilities": {f"{h}-{a}": round(p, 8) for (h, a), p in sorted(grid.items(), key=lambda item: item[1], reverse=True)[:10]},
            "sample_size": home_n + away_n,
            "data_basis": data_basis,
            "uncertainty": uncertainty,
            "factors": factors,
        }


def load_tuned_params(path: Optional[str] = None) -> Dict[str, float]:
    """Načte parametry z config/model_params.yaml (vytváří je jen `app.statistics.backtest --write-config`).
    Soubor není – žádná změna; neplatné/mimo rozsah hodnoty se ignorují. Nic nemutuje."""
    import os
    if os.getenv("FAE_TUNED_PARAMS", "1") == "0":
        return {}
    config_path = path or os.path.join(os.path.dirname(__file__), "..", "..", "config", "model_params.yaml")
    if not os.path.exists(config_path):
        return {}
    try:
        import yaml
        with open(config_path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        params = data.get("params", data) if isinstance(data, dict) else {}
        return ModelParams.resolve(params).tuned()
    except Exception:
        return {}


# Výchozí přepisy z configu (použijí se, když volající nepředá explicitní `params`).
_ACTIVE_OVERRIDES: Dict[str, float] = load_tuned_params()


# --- Ablacní prepinace signalu (TODO logika predikce; vychozi = vse zapnute) ---
# Slouzi vylucne pro reprodukovatelny ablacni backtest (app/statistics/backtest.py
# --ablation) a testy. Produktni beh nikdy prepinace nemeni: vychozi stav je
# True pro vsechny signaly a zadny produktni kod je nesmi zapsat.
SIGNAL_SWITCH_KEYS = ("recency_weighting", "xg_elo")
_SIGNAL_SWITCH_KEYS = SIGNAL_SWITCH_KEYS
_SIGNAL_SWITCHES: Dict[str, bool] = {key: True for key in SIGNAL_SWITCH_KEYS}


def get_signal_switches() -> Dict[str, bool]:
    """Vraci aktualni ablacni prepinace signalu (True = signal zapnuty)."""
    return dict(_SIGNAL_SWITCHES)


def set_signal_switches(**flags: bool) -> Dict[str, bool]:
    """Nastavi vybrane prepinace (nezname klice ignoruje) a vrati novy stav."""
    for key, value in flags.items():
        if key in _SIGNAL_SWITCH_KEYS:
            _SIGNAL_SWITCHES[key] = bool(value)
    return get_signal_switches()


def reset_signal_switches() -> None:
    """Obnovi vychozi produktni stav (vsechny signaly zapnute)."""
    for key in _SIGNAL_SWITCH_KEYS:
        _SIGNAL_SWITCHES[key] = True


# --- Rating engine (TODO Presnost tipu - opponent_ratings; experimentalni, vychozi "heuristic") ---
# Podobne ablacnim prepinacum slouzi jen pro reprodukovatelny backtest a testy.
# Produkce nikdy engine nemeni: vychozi "heuristic" je produktni chovani.
RATING_ENGINES = ("heuristic", "dc_mle")
_RATING_ENGINE = "heuristic"


def get_rating_engine() -> str:
    """Vraci aktivni rating engine (vychozi 'heuristic')."""
    return _RATING_ENGINE


def set_rating_engine(engine: str) -> str:
    """Nastavi rating engine ('heuristic' nebo 'dc_mle') a vrati novy stav."""
    global _RATING_ENGINE
    if engine not in RATING_ENGINES:
        raise ValueError(f"Nezname rating engine: {engine!r}")
    _RATING_ENGINE = engine
    return _RATING_ENGINE


def reset_rating_engine() -> None:
    """Obnovi vychozi produktni rating engine ('heuristic')."""
    global _RATING_ENGINE
    _RATING_ENGINE = "heuristic"
