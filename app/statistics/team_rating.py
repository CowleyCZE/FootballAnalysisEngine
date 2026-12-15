"""Cutoff-safe xG-based team attack and defence ratings.

The ratings describe a team's expected xG production and xGA allowance relative
to the league mean. They use only completed matches supplied by the caller and
never infer missing xG values.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

DEFAULT_ITERATIONS = 3
DEFAULT_SHRINK = 5.0
DEFAULT_MIN_RATING = 0.6
DEFAULT_MAX_RATING = 1.6


def _finite_non_negative(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def filter_matches_before(rows: Iterable[Mapping[str, Any]], cutoff: str) -> List[Mapping[str, Any]]:
    """Return completed matches strictly before an ISO date/datetime cutoff."""
    result = []
    for row in rows:
        played_at = str(row.get("scheduled_at") or row.get("match_date") or "")
        if not played_at or played_at >= cutoff:
            continue
        if row.get("home_goals") is None or row.get("away_goals") is None:
            continue
        result.append(row)
    return result


def compute_xg_team_ratings(
    rows: Iterable[Mapping[str, Any]],
    league_mean: float,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    shrink: float = DEFAULT_SHRINK,
    rating_min: float = DEFAULT_MIN_RATING,
    rating_max: float = DEFAULT_MAX_RATING,
) -> Dict[int, Tuple[float, float]]:
    """Compute opponent-adjusted xG attack and defence ratings.

    Returns ``{team_id: (attack_rating, defence_rating)}``. A rating of 1.0 is
    league average; attack above 1.0 creates more xG than average, while defence
    above 1.0 allows more xG than average.
    """
    if league_mean <= 0 or not math.isfinite(league_mean):
        return {}
    observations: Dict[int, List[Tuple[int, float, float]]] = {}
    for row in rows:
        try:
            home = int(row["home_team_id"])
            away = int(row["away_team_id"])
        except (KeyError, TypeError, ValueError):
            continue
        home_xg = _finite_non_negative(row.get("home_xg"))
        away_xg = _finite_non_negative(row.get("away_xg"))
        home_xga = _finite_non_negative(row.get("home_xga"))
        away_xga = _finite_non_negative(row.get("away_xga"))
        if None in (home_xg, away_xg, home_xga, away_xga):
            continue
        observations.setdefault(home, []).append((away, float(home_xg), float(home_xga)))
        observations.setdefault(away, []).append((home, float(away_xg), float(away_xga)))
    if not observations:
        return {}
    lo = max(0.05, float(rating_min))
    hi = max(lo, float(rating_max))
    shrink = max(0.0, float(shrink))
    attack = {team: 1.0 for team in observations}
    defence = {team: 1.0 for team in observations}
    for _ in range(max(0, int(iterations))):
        next_attack: Dict[int, float] = {}
        next_defence: Dict[int, float] = {}
        for team, games in observations.items():
            sample = len(games)
            raw_attack = sum(xg_for / max(0.05, defence[opponent]) for opponent, xg_for, _ in games) / sample / league_mean
            raw_defence = sum(xga_for / max(0.05, attack[opponent]) for opponent, _, xga_for in games) / sample / league_mean
            next_attack[team] = min(hi, max(lo, (sample * raw_attack + shrink) / (sample + shrink)))
            next_defence[team] = min(hi, max(lo, (sample * raw_defence + shrink) / (sample + shrink)))
        attack, defence = next_attack, next_defence
    return {team: (round(attack[team], 6), round(defence[team], 6)) for team in observations}


# --- Dixon-Coles MLE ratingy s časovým úbytkem (TODO Přesnost tipů - opponent_ratings) ---------------
# Experimentální náhrada heuristického 3-iteračního odhadu: vážená maximum likelihood
# (Poisson, log-link) s exponenciálním poklesem váh zápasů podle stáří. Výchozí
# produkční cesta zůstává heuristika — MLE se zapíná jen přes rating engine "dc_mle".

DEFAULT_TIME_DECAY_XI = 0.0030  # za den (poloviční váha po ~231 dnech)
DEFAULT_MLE_MAX_ITERATIONS = 300
DEFAULT_MLE_TOLERANCE = 1e-10
_LOG_CLAMP = 6.0  # log-ratingy omezeny na [-6, 6], aby nula vstřelených gólů nedávala -inf


def _parse_match_datetime(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def compute_dc_mle_ratings(
    rows: Iterable[Mapping[str, Any]],
    league_mean: float,
    *,
    time_decay_xi: float = DEFAULT_TIME_DECAY_XI,
    rating_min: float = DEFAULT_MIN_RATING,
    rating_max: float = DEFAULT_MAX_RATING,
    shrink: float = DEFAULT_SHRINK,
    max_iterations: int = DEFAULT_MLE_MAX_ITERATIONS,
    tolerance: float = DEFAULT_MLE_TOLERANCE,
    reference_at: Optional[str] = None,
) -> Dict[int, Tuple[float, float]]:
    """Časově vážený Dixon-Coles MLE odhad útoku a obrany (multiplicativní, 1,0 = průměr).

    Model: log(lambda_domácí) = mu + atk[domácí] + def[hosté] a symetricky pro hosté.
    Žádný samostatný člen domácí výhody — tu řeší downstream venue split v _team_rates,
    takže ratingy jsou přímo srovnatelné s heuristickým `opponent_ratings`.
    Každý zápas má váhu exp(-xi * dni_pred_referencí); reference je nejnovější zápas
    v dodaných řádcích (nebo explicitní `reference_at`) — funkce je tedy cutoff-safe.
    Aktualizace parametrů jsou uzavřené kroky koordinátního ascentu vážené Poissonovy
    věrohodnosti (monotonní konvergence, čistý Python bez numpy/scipy).
    Vrací {team_id: (attack_rating, defence_rating)}; prázdný výsledek bez použitelných dat.
    """
    if league_mean is None or not math.isfinite(float(league_mean)) or float(league_mean) <= 0:
        return {}
    matches: List[Tuple[int, int, float, float, datetime]] = []
    for row in rows:
        try:
            home = int(row["home_team_id"])
            away = int(row["away_team_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if home == away:
            continue
        try:
            hg, ag = float(row["home_goals"]), float(row["away_goals"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(hg) and math.isfinite(ag) and hg >= 0 and ag >= 0):
            continue
        played_at = _parse_match_datetime(row.get("scheduled_at") or row.get("match_date"))
        if played_at is None:
            # Bez data nelze určit váhu vůči referenci — řádek zahodíme, aby nezkresloval váhy.
            continue
        matches.append((home, away, hg, ag, played_at))
    if not matches:
        return {}
    xi = max(0.0, float(time_decay_xi))
    reference = _parse_match_datetime(reference_at) if reference_at else max(m[4] for m in matches)
    if reference is None:
        reference = max(m[4] for m in matches)
    weighted: List[Tuple[float, int, int, float, float]] = []
    for home, away, hg, ag, played_at in matches:
        days = max(0.0, (reference - played_at).total_seconds() / 86400.0)
        weighted.append((math.exp(-xi * days), home, away, hg, ag))
    if all(w <= 0.0 for w, *_ in weighted):
        return {}

    teams = sorted({t for _, h, a, _, _ in weighted for t in (h, a)})
    games: Dict[int, List[Tuple[float, int, float, float]]] = {t: [] for t in teams}
    for w, home, away, hg, ag in weighted:
        games[home].append((w, away, hg, ag))
        games[away].append((w, home, ag, hg))

    atk = {t: 0.0 for t in teams}
    dfn = {t: 0.0 for t in teams}
    mu = math.log(float(league_mean))
    total_goals_weight = sum(w * (hg + ag) for w, _, _, hg, ag in weighted)
    if total_goals_weight <= 0:
        return {}
    for _ in range(max(1, int(max_iterations))):
        delta = 0.0
        denominator = sum(
            w * (math.exp(atk[h] + dfn[a]) + math.exp(atk[a] + dfn[h]))
            for w, h, a, _, _ in weighted
        )
        if denominator <= 0:
            return {}
        mu = math.log(total_goals_weight / denominator)
        for team in teams:
            num = sum(w * gf for w, _, gf, _ in games[team])
            den = sum(w * math.exp(mu + dfn[opp]) for w, opp, _, _ in games[team])
            updated = math.log(num / den) if num > 0 and den > 0 else -_LOG_CLAMP
            updated = max(-_LOG_CLAMP, min(_LOG_CLAMP, updated))
            delta = max(delta, abs(updated - atk[team]))
            atk[team] = updated
        for team in teams:
            num = sum(w * ga for w, _, _, ga in games[team])
            den = sum(w * math.exp(mu + atk[opp]) for w, opp, _, _ in games[team])
            updated = math.log(num / den) if num > 0 and den > 0 else -_LOG_CLAMP
            updated = max(-_LOG_CLAMP, min(_LOG_CLAMP, updated))
            delta = max(delta, abs(updated - dfn[team]))
            dfn[team] = updated
        if delta < tolerance:
            break

    # Identifikovatelnost: posun konstant zachovava lambda, normalizujeme prumer atk/dfn na 0.
    mean_atk = sum(atk.values()) / len(atk)
    mean_dfn = sum(dfn.values()) / len(dfn)
    mu += mean_atk + mean_dfn
    atk = {t: v - mean_atk for t, v in atk.items()}
    dfn = {t: v - mean_dfn for t, v in dfn.items()}

    lo = max(0.05, float(rating_min))
    hi = max(lo, float(rating_max))
    shrink_k = max(0.0, float(shrink))
    result: Dict[int, Tuple[float, float]] = {}
    for team in teams:
        sample = sum(w for w, *_ in games[team])
        raw_atk = math.exp(atk[team])
        raw_dfn = math.exp(dfn[team])
        n = sample + shrink_k
        shrunk_atk = (sample * raw_atk + shrink_k) / n if n > 0 else raw_atk
        shrunk_dfn = (sample * raw_dfn + shrink_k) / n if n > 0 else raw_dfn
        result[team] = (shrunk_atk, shrunk_dfn)
    # Normalizace geometrickych prumeru na 1 (ratingy jsou relativni vuci lize).
    log_atk = [math.log(max(1e-9, v[0])) for v in result.values()]
    gm = math.exp(sum(log_atk) / len(log_atk)) if log_atk else 1.0
    if gm > 0:
        result = {t: (a / gm, d * gm) for t, (a, d) in result.items()}
    return {t: (round(min(hi, max(lo, a)), 6), round(min(hi, max(lo, d)), 6)) for t, (a, d) in result.items()}
