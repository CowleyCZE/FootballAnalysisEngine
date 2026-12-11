import re
import unicodedata
from datetime import datetime
from typing import Optional, List
from urllib.parse import urlparse

from app.statistics.history_autofill import (
    _load_alias_groups,
    resolve_team_key,
    ALIASES_FILE,
)


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _team_forms(name: str) -> list[str]:
    """Canonical and configured aliases, folded for accent-insensitive matching."""
    key = resolve_team_key(name)
    forms = {str(name or "")}
    for group in _load_alias_groups(str(ALIASES_FILE)):
        if any(resolve_team_key(item) == key for item in group):
            forms.update(group)
    return [form for form in (_fold(item) for item in forms) if form]


# Kontextová slova odlišující fotbalový obsah od jiných témat (běhy 117–124:
# "Sigma" klubu Sigma Olomouc splynul se značkou fotooptiky sigma-global.com / sigmabenelux.com,
# 228 falešných claims z 511). Gated je jen tokenová shoda; celý název klubu se přijímá vždy.
#
# Běh 19. kola (10. 12. 2026, runs 133–140, docs/live_run_20261210b.md): jednoznačné
# jedno slabé slovo nestačí — živý snippet sigma-global.com obsahoval běžné slovo
# "lineup" ("Explore our lineup of lenses") a dostal kredit 0.25; sigma.bike/sigma.nl
# (kola/produkty) a fr.wikipedia (řecké písmeno) prošly stejně. Proto dvouúrovňový
# model: silné jednoznačné tokeny stačí samy, slabé (výjimečně i nefotbalové —
# "match" v "perfect match", "kolo" u kol, "lineup" v e-shopu) teprve 2 různé.
FOOTBALL_CONTEXT_TOKENS = frozenset({
    "fotbal", "fotbalovy", "football", "soccer", "liga", "league", "gol", "golu", "goly",
    "goal", "goals", "sestava", "lineup", "lineups", "tabulka", "standings", "kolo",
    "zapas", "utkani", "match", "trener", "coach", "brankar", "goalkeeper", "strelec",
    "vyhra", "prohra", "remiza", "turnaj", "stadion", "stadium", "kapitan",
})

FOOTBALL_STRONG_CONTEXT_TOKENS = frozenset({
    "fotbal", "fotbalovy", "football", "soccer", "gol", "golu", "goly", "sestava",
    "zapas", "utkani", "brankar", "goalkeeper", "strelec", "remiza", "stadion", "stadium",
})
# České kmeny, které smí matchovat i ohebné tvary ("remizovala", "sestavou",
# "brankářem", "fotbalzpravy.cz")– jen pro jednoznačně fotbalové tokeny.
FOOTBALL_STRONG_STEMS = frozenset({"fotbal", "brankar", "remiza", "sestava", "zapas", "utkani", "stadion", "strelec"})
FOOTBALL_WEAK_CONTEXT_TOKENS = frozenset(FOOTBALL_CONTEXT_TOKENS - FOOTBALL_STRONG_CONTEXT_TOKENS)


def has_football_context(text: str) -> bool:
    """Obsahuje text spolehlivý fotbalový kontext (bez diakritiky)?

    Silné tokeny (fotbal, brankar, sestava, ...) stačí samy — včetně tvarov
    se stejným kmenem. Slabé (match, kolo, lineup, liga, ...) musí být
    přítomy aspoň 2 různé, jinak je jen šum běžné angličtiny/češtiny.
    """
    words = set(re.findall(r"[a-z0-9]+", text or ""))
    if not words:
        return False
    if words & FOOTBALL_STRONG_CONTEXT_TOKENS:
        return True
    for stem in FOOTBALL_STRONG_STEMS:
        if any(word.startswith(stem) for word in words):
            return True
    return len(words & FOOTBALL_WEAK_CONTEXT_TOKENS) >= 2


def _team_match(text: str, name: str) -> tuple[bool, bool]:
    """Return (matched, exact alias phrase matched), without short token matches."""
    forms = _team_forms(name)
    if any(re.search(rf"(?<![a-z0-9]){re.escape(form)}(?![a-z0-9])", text) for form in forms):
        return True, True
    # Fallback for publisher titles that abbreviate a multiword official name;
    # require a distinctive token, never only a city/prefix such as "Praha".
    ignored = {"club", "real", "city", "town", "praha", "prague", "united", "sport", "sporting"}
    tokens = {token for form in forms for token in form.split()
              if len(token) >= 5 and token not in ignored and token not in {"football"}}
    return any(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text) for token in tokens), False


def mentions_reserve_team(text: str, *teams: Optional[str]) -> bool:
    """Bý tým po jménu klubu: „1. FC Slovácko B vs FC Zlín B“ (běžná forma na Sofascore/Flashscore)."""
    low = _fold(text)
    for team in teams:
        for name in _team_forms(str(team or "")):
            if name and re.search(rf"(?<![a-z0-9]){re.escape(name)}\s+b(?![a-z0-9])", low):
                return True
    return False

YOUTH_RESERVE_KEYWORDS = {
    "u15", "u16", "u17", "u18", "u19", "u21", "u23",
    "under-15", "under-17", "under-18", "under-19", "under-21", "under-23",
    "youth", "dorost", "juniors", "b team", "reserves", "rezerva", "u-19", "u-21",
    "b-tým", "b-team", "akademie", "academy", "u19s", "u21s"
}

AMBIGUOUS_DOMAINS = {
    "youtube.com", "m.youtube.com", "tiktok.com", "instagram.com", "facebook.com", "x.com", "twitter.com"
}


def calculate_identity_confidence(
    result,
    home_team: Optional[str] = None,
    away_team: Optional[str] = None,
    competition: Optional[str] = None,
    scheduled_at: Optional[datetime] = None
) -> float:
    title = getattr(result, 'title', '') or ''
    content = getattr(result, 'content', '') or ''
    url = getattr(result, 'url', '') or ''
    text = _fold(f"{title} {content} {url}")

    # If result is explicitly youth/reserve, severely penalize identity confidence unless requested team is youth/reserve
    if any(kw in text for kw in YOUTH_RESERVE_KEYWORDS) or mentions_reserve_team(text, home_team, away_team):
        ht_req_youth = home_team and any(kw in home_team.lower() for kw in YOUTH_RESERVE_KEYWORDS)
        at_req_youth = away_team and any(kw in away_team.lower() for kw in YOUTH_RESERVE_KEYWORDS)
        if not ht_req_youth and not at_req_youth:
            return 0.0

    confidence = 0.0

    # Team presence checks
    # Tokenová shoda (bez celého názvu klubu) dává kredit jen s fotbalovým kontextem:
    # běhy 117–124 propustily fotooptiku sigma-global.com jako "Sigma Olomouc"
    # (token "sigma" = práh 0.25), 228 falešných claims z 511.
    def _credit(matched: bool, exact: bool) -> float:
        if exact:
            return 0.35
        if matched and has_football_context(text):
            return 0.25
        return 0.0

    ht_matched = False
    if home_team and home_team.strip():
        ht_matched, ht_exact = _team_match(text, home_team)
        credit = _credit(ht_matched, ht_exact)
        confidence += credit
        if credit == 0.0:
            ht_matched = False

    at_matched = False
    if away_team and away_team.strip():
        at_matched, at_exact = _team_match(text, away_team)
        credit = _credit(at_matched, at_exact)
        confidence += credit
        if credit == 0.0:
            at_matched = False

    # When both teams are requested:
    if home_team and away_team:
        # If one team is completely missing, penalty to prevent single-team articles from scoring high
        if not ht_matched or not at_matched:
            return 0.0

        # Check for venue / hosting indication or swapped teams
        # E.g. "away_team vs home_team" or "away_team at home_team" vs "home_team vs away_team"
        ht_pos = next((text.find(form) for form in _team_forms(home_team) if form in text), -1) if ht_matched else -1
        at_pos = next((text.find(form) for form in _team_forms(away_team) if form in text), -1) if at_matched else -1

        # If both exact names appear and away team appears before home team with vs/v, check if swapped
        if ht_pos != -1 and at_pos != -1:
            snippet_between = text[min(ht_pos, at_pos):max(ht_pos, at_pos) + len(home_team) + len(away_team)]
            if at_pos < ht_pos and (" vs " in snippet_between or " - " in snippet_between or " v " in snippet_between):
                # Swapped home and away teams penalty
                confidence -= 0.3

    elif not home_team and not away_team:
        confidence += 0.2

    # Competition check
    if competition and competition.strip():
        comp_lower = _fold(competition)
        if comp_lower in text:
            confidence += 0.2
        else:
            # If competition is specified but not in text, small deduction
            confidence -= 0.1

    # Date / Year check
    if scheduled_at:
        date_iso = scheduled_at.strftime("%Y-%m-%d")
        year_str = str(scheduled_at.year)
        if date_iso in text or scheduled_at.strftime("%d.%m.%Y") in text or scheduled_at.strftime("%d/%m/%Y") in text:
            confidence += 0.1
        elif year_str in text:
            confidence += 0.05

    # Zaokrouhlení na 6 desetinných míst: aritmetika floatů jinak vrací artefakty
    # typu 0.24999999999999997 (0.35 za celé jméno − 0.1 za chybějící soutěž),
    # které porovnání `confidence < 0.25` v SearchEngine marginalně vyřadilo
    # i pro legitimní klubové stránky s přesnou shodou celého názvu.
    return round(max(0.0, min(1.0, confidence)), 6)


def calculate_relevance(
    result,
    team: str = "",
    topic_terms: Optional[List[str]] = None,
    source_priority: int = 0,
    source_authority: float = 0.0,
    data_cutoff_at: Optional[datetime] = None,
    home_team: Optional[str] = None,
    away_team: Optional[str] = None,
    competition: Optional[str] = None
) -> float:
    score = 0.0
    title = _fold(getattr(result, "title", ""))
    url = _fold(getattr(result, "url", ""))
    content = _fold(getattr(result, "content", ""))
    text = f"{title} {content}"

    # Authority bonus
    score += source_authority * 25.0

    # Main team / query team match
    target_team = team or home_team or ""
    target_forms = _team_forms(target_team) if target_team else []
    if target_forms and any(form in title for form in target_forms):
        score += 30.0
    elif target_forms and any(form in url for form in target_forms):
        score += 20.0

    away_forms = _team_forms(away_team) if away_team else []
    if away_forms and any(form in title for form in away_forms):
        score += 25.0

    # Youth / reserve penalty
    if any(kw in text for kw in YOUTH_RESERVE_KEYWORDS) or mentions_reserve_team(text, target_team, away_team):
        score -= 80.0

    # Ambiguity penalty for video/social platforms or generic content
    domain = ""
    try:
        domain = urlparse(url).netloc.lower()
        if domain.startswith("www."):
            domain = domain[4:]
    except Exception:
        pass

    if domain in AMBIGUOUS_DOMAINS:
        score -= 40.0

    # Topic terms match
    for term in (topic_terms or []):
        term_lower = term.lower()
        if term_lower in title:
            score += 15.0
        elif term_lower in content:
            score += 10.0

    score += min(source_priority // 10, 20)

    # Freshness / Cutoff calculation
    if data_cutoff_at and getattr(result, "published_at", None):
        try:
            pub_date = datetime.fromisoformat(str(result.published_at).replace("Z", "+00:00"))
            if pub_date.tzinfo is None and getattr(data_cutoff_at, "tzinfo", None) is not None:
                pub_date = pub_date.replace(tzinfo=data_cutoff_at.tzinfo)
            elif data_cutoff_at.tzinfo is None and pub_date.tzinfo is not None:
                data_cutoff_at = data_cutoff_at.replace(tzinfo=pub_date.tzinfo)
            if pub_date > data_cutoff_at:
                score -= 100.0
            else:
                days_diff = (data_cutoff_at - pub_date).days
                if days_diff <= 7:
                    score += 20.0
                elif days_diff <= 30:
                    score += 10.0
                elif days_diff <= 90:
                    score += 5.0
        except Exception:
            pass

    return max(0.0, score)
