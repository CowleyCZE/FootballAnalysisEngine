# -*- coding: utf-8 -*-
"""Fotbalov\u00fd kontext pro tokenovou shodu identity (b\u011bhy 117\u2013124, 9. 12. 2026).

"Sigma" klubu Sigma Olomouc splynul se zna\u010dkou fotooptiky: sigma-global.com a
sigmabenelux.com pro\u0161ly identitn\u00edm filtrem (token "sigma" dal kredit 0.25
= práh) a vytvo\u0159ily 228 fale\u0161ných claims z 511. Tokenová shoda bez celého
názvu klubu teď dává identitní kredit jen s fotbalovým kontextem; celý
název klubu se přijímá vždy.
"""
from types import SimpleNamespace

from app.research.team_mention import mentions_any_team
from app.search.relevance import calculate_identity_confidence


def _res(title, content, url):
    return SimpleNamespace(title=title, content=content, url=url, published_at=None)


OPTICS = _res(
    "Sigma Lenses",
    "The Sigma 35mm F1.2 Art lens for mirrorless cameras. Specifications, reviews and firmware.",
    "https://www.sigma-global.com/en/lenses/",
)
OPTICS_BENELUX = _res(
    "Sigma | Snel | Benelux",
    "Discover Sigma lenses and cameras for photographers in the Benelux region.",
    "https://www.sigmabenelux.com/nl/",
)
FOOTBALL_TOKEN_ONLY = _res(
    "Sigma beat Opava",
    "Sigma won 2:1 at home in front of 4 000 fans, coach praised the defensive work.",
    "https://www.fotbalzpravy.cz/clanek/sigma-opava",
)
OFFICIAL_SITE = _res(
    "Sigma Olomouc",
    "Ofici\u00e1ln\u00ed str\u00e1nky klubu.",
    "https://fksigma.cz/",
)
CZECH_REPORT = _res(
    "Zpr\u00e1vy ze stadionu",
    "Sestava, tabulka a v\u00fdsledky 18. kola; Sigma remizovala s Teplicemi.",
    "https://iliga.cz/sigma",
)


def test_identity_confidence_rejects_optics_token_match():
    assert calculate_identity_confidence(OPTICS, home_team="Sigma Olomouc") == 0.0
    assert calculate_identity_confidence(OPTICS_BENELUX, home_team="Sigma Olomouc") == 0.0


def test_full_team_name_matches_without_football_context():
    assert calculate_identity_confidence(OFFICIAL_SITE, home_team="Sigma Olomouc") >= 0.35


def test_token_match_with_football_context_is_accepted():
    assert calculate_identity_confidence(FOOTBALL_TOKEN_ONLY, home_team="Sigma Olomouc") >= 0.25


def test_czech_football_context_words_are_recognized():
    assert calculate_identity_confidence(CZECH_REPORT, home_team="Sigma Olomouc") >= 0.25


def test_team_mention_prefilter_drops_optics_results():
    assert mentions_any_team(OPTICS, ["Sigma Olomouc"]) is False
    assert mentions_any_team(OPTICS_BENELUX, ["Sigma Olomouc"]) is False
    assert mentions_any_team(FOOTBALL_TOKEN_ONLY, ["Sigma Olomouc"]) is True
    assert mentions_any_team(CZECH_REPORT, ["Sigma Olomouc"]) is True


# --- Beh 19. kola (10. 12. 2026, runs 133-140, docs/live_run_20261210b.md):
# zivy snippet sigma-global.com obsahoval bezne slovo "lineup" a token "sigma"
# dostal kredit 0.25; sigma.bike ("kolo"), sigma.nl a sigmacoatings.com
# ("perfect match") prosly stejne. Jeden slaby token therefore nestaci.

LINEUP_OPTICS = _res(
    "Discover Sigma's wide range of lenses",
    "Explore our lineup of the latest mirrorless-dedicated lenses, from macro to telephoto.",
    "https://www.sigma-global.com/en/lenses",
)
BIKE = _res(
    "Kola a příslušenství",
    "Silniční kolo a horské kolo pro závodníky.",
    "https://sigma.bike/",
)
PAINT = _res(
    "Sigma Coatings",
    "Perfect colour match for professional painters.",
    "https://www.sigmacoatings.com/",
)
WIKI_LETTER = _res(
    "Sigma - Wikipédia",
    "Pour les articles homonymes, voir Sigma (homonymie). Versions modernes de la lettre grecque sigma.",
    "https://fr.wikipedia.org/wiki/Sigma",
)
TWO_WEAK_TOKENS = _res(
    "Sigma v lize: tabulka a vyhledy",
    "Liga zverejnila novou tabulku, jedna tabulka Sigma lezi na sestupove pozici.",
    "https://example.com/sigma-liga",
)


def test_single_weak_token_lineup_does_not_create_context():
    assert calculate_identity_confidence(LINEUP_OPTICS, home_team="Sigma Olomouc") == 0.0


def test_single_weak_token_kolo_and_match_do_not_create_context():
    assert calculate_identity_confidence(BIKE, home_team="Sigma Olomouc") == 0.0
    assert calculate_identity_confidence(PAINT, home_team="Sigma Olomouc") == 0.0


def test_wiki_greek_letter_page_is_rejected():
    assert calculate_identity_confidence(WIKI_LETTER, home_team="Sigma Olomouc") == 0.0


def test_two_distinct_weak_tokens_create_context():
    assert calculate_identity_confidence(TWO_WEAK_TOKENS, home_team="Sigma Olomouc") >= 0.25


def test_team_mention_prefilter_drops_live_optics_snippet():
    assert mentions_any_team(LINEUP_OPTICS, ["Sigma Olomouc"]) is False
    assert mentions_any_team(BIKE, ["Sigma Olomouc"]) is False
def test_exact_name_with_competition_deduction_not_rejected_by_rounding():
    """Regression (run 145, 13. 12. 2026): 0.35 (exact club name) - 0.1 (competition
    missing in text) yielded 0.24999999999999997 and the single-team threshold 0.25
    marginally rejected legitimate club pages. Confidence is now rounded to 6 dp."""
    result = SimpleNamespace(
        title="SK Sigma Olomouc \u2013 zpr\u00e1vy a tabulka",
        content="Fotbalov\u00e9 zpr\u00e1vy: sestava, brank\u00e1\u0159, v\u00fdsledky.",
        url="https://sigmafotbal.cz/clanek",
    )
    conf = calculate_identity_confidence(result, home_team="Sigma Olomouc", competition="Chance Liga")
    assert conf >= 0.25, conf
