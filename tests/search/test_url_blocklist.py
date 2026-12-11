from app.search.models import SearchResult
from app.search.sport_filter import is_blocked_url, is_football_content


def test_blocked_urls_from_real_run():
    for url in (
        "https://www.eliteprospects.com/team/162/hc-slavia-praha/transfers",
        "https://cs.wikipedia.org/wiki/HC_Slavia_Praha",
        "https://cs.wikipedia.org/wiki/Kategorie:Fotbalisté_SK_Slavia_Praha",
        "https://www.idatabaze.cz/katalog/zdravi/traumatologicke-ambulance/jablonec-nad-nisou",
    ):
        assert is_blocked_url(url), url


def test_football_urls_not_blocked():
    assert not is_blocked_url("https://sempremilan.com/uel-preview-slavia-praha-vs-ac-milan")
    res = SearchResult(title="Slavia preview", content="football match goal", url="https://sports.yahoo.com/articles/preview-tottenham-vs-slavia-praha.html")
    assert is_football_content(res)


def test_sigma_brand_domains_are_blocked():
    from app.search.sport_filter import is_blocked_url, is_noise_domain
    from app.search.models import SearchResult
    from app.research.source_selector import is_blocked_source

    for url in (
        "https://www.sigma-global.com/en/lenses/",
        "https://www.sigmabenelux.com/nl/",
        "https://www.sigma.nl/produkty",
        "https://www.sigmacoatings.com/",
        "https://sigma.bike/nl-be/",
    ):
        assert is_noise_domain(url), url
        assert is_blocked_url(url), url
        assert is_blocked_source(url), url


def test_sport_filter_drops_sigma_brand_results():
    from app.search.sport_filter import filter_sports_results
    optics = SearchResult(
        title="Sigma Lenses",
        content="Explore our lineup of lenses and cameras for photographers.",
        url="https://www.sigma-global.com/en/lenses/",
    )
    football = SearchResult(
        title="Sigma Olomouc - Teplice",
        content="Fotbalov\u00fd z\u00e1pas 18. kola Chance Ligy na stadionu v Olomouci.",
        url="https://fotbal.cz/clanek/sigma-teplice",
    )
    kept = filter_sports_results([optics, football])
    assert [r.url for r in kept] == [football.url]


def test_evidence_extractor_skips_blocked_domain_docs():
    from app.research.evidence_extractor import EvidenceExtractor

    doc = {
        "title": "Sigma Lenses",
        "text": "Explore our lineup of lenses. The Sigma 35mm F1.2 Art lens wins awards.",
        "url": "https://www.sigma-global.com/en/lenses/",
    }
    assert EvidenceExtractor().extract_evidence(
        doc, "TEAM_PROFILE", entities=["Sigma Olomouc"]
    ) == []
