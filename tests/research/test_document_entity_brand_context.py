# -*- coding: utf-8 -*-
"""Víceznačné jednoslovné formy klubu vyžadují fotbalový kontext i na úrovni dokumentu (běh 141).

Reziduálních 14 falešných Sigma claims (11. 12. 2026, docs/live_run_20261211c.md):
document_mentions_entity pustila crawlerovaný obsah sigma-global.com apod., protože
jednoslovná forma "sigma" z entity_forms nebyla v AMBIGUOUS_TOKENS a nevyžadovala
kontext. "Sigma" je nyní v AMBIGUOUS_TOKENS a víceznačné jednoslovné formy
vyžadují unifikovaný kontext (původní fráze ∪ dvouúrovňové tokeny);
jednoznačné jednoslovné kluby (Teplice, Jablonec) i víceslovné formy projdou bez kontextu.
"""
from app.research.relevance_filter import (
    AMBIGUOUS_TOKENS,
    document_mentions_entity,
    is_ambiguous_form,
)

SIGMA_FORMS = {"sigma olomouc", "sigma", "olomouc"}

CAMERA_PAGE = (
    "Sigma Corporation of America. Explore our lineup of lenses, cameras and accessories. "
    "The Sigma 35mm F1.2 Art lens for mirrorless camera systems. Firmware updates available."
)
BIKE_PAGE = (
    "Sparta fietsen en e-bikes. Ontdek het assortiment stadsfietsen en mountenbike modellen "
    "in de webshop. Service en onderhoud van uw fiets."
)
FOOTBALL_SIGMA = (
    "Sigma porazila Teplice 3:1. Fotbalisté Sigma Olomouc vyhráli fotbalový zápas 18. kola "
    "poté, co střelec vstřelil dva góly."
)
TWO_WEAK_SIGMA = (
    "Sigma enters the league match with a full stadium of supporters and lineup changes."
)


def test_camera_page_with_single_token_sigma_is_rejected():
    assert not document_mentions_entity(CAMERA_PAGE, SIGMA_FORMS)


def test_bike_page_with_single_token_sparta_is_rejected():
    assert not document_mentions_entity(BIKE_PAGE, {"sparta praha", "sparta", "praha"})


def test_full_team_name_is_accepted_without_context():
    assert document_mentions_entity("Zápas se odehraje na Maybe; Sigma Olomouc hraje doma.", SIGMA_FORMS)


def test_single_token_with_football_context_is_accepted():
    assert document_mentions_entity(FOOTBALL_SIGMA, SIGMA_FORMS)


def test_single_token_with_two_weak_tokens_is_accepted():
    assert document_mentions_entity(TWO_WEAK_SIGMA, SIGMA_FORMS)


def test_sigma_is_registered_as_ambiguous_token():
    assert "sigma" in AMBIGUOUS_TOKENS
    assert is_ambiguous_form("sigma")
    assert not is_ambiguous_form("sigma olomouc")


def test_ancient_sparta_still_rejected():
    text = (
        "Sparta was a city-state in Laconia. Helots were enslaved by the Spartiates. "
        "Rivalry with Athens and Thebes marked the Peloponnesian War, 480 BCE."
    )
    assert not document_mentions_entity(text, {"sparta praha", "sparta", "praha"})


def test_real_football_article_survives():
    text = (
        "AC Sparta Praha remizovala s Viktorií Plzeň 1:1. Sestava domácích bez zraněného "
        "brankáře; stadion Letná byl vyprodán a trenér chválil zápas."
    )
    assert document_mentions_entity(text, {"sparta praha", "sparta", "praha"})


def test_unambiguous_single_word_club_passes_without_context():
    """Regrese: stránky typu "Teplice injury news" nesmí nové pravidlo zahodit."""
    haystack = "Teplice injury news. Defender Novak is injured and will miss the derby."
    assert document_mentions_entity(haystack, {"teplice"})


def test_old_phrase_context_still_accepted():
    """Původní fráze (uefa, chance liga, kickoff) zůstávají platným kontextem."""
    assert document_mentions_entity("Sparta plays in UEFA competitions this season.", {"sparta praha", "sparta", "praha"})
