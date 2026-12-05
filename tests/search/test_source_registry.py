from app.search.source_registry import SearchSourceRegistry
from app.research.source_registry import SourceRegistry


def test_search_and_research_registry_share_the_same_classification():
    search_registry = SearchSourceRegistry()
    research_registry = SourceRegistry()

    for url in (
        "https://www.arsenal.com/news/example",
        "https://www.bbc.com/sport/football/example",
        "https://www.unknown-example.test/story",
    ):
        assert search_registry.get_info(url) == research_registry.get_domain_info(url)


def test_registry_uses_shared_yaml_configuration():
    registry = SearchSourceRegistry()

    assert registry.get_info("https://www.fcbayern.com/news/example")["authority"] == 1.0
    assert registry.get_info("https://www.bbc.co.uk/sport/example")["source_type"] == "major_news"
    assert registry.get_info("https://unknown.example/article")["source_type"] == "unknown"
    assert registry.get_info("https://unknown.example/article")["authority"] == 0.2


def test_publisher_id_unifies_subdomains_of_registered_domain():
    registry = SearchSourceRegistry()

    assert registry.get_publisher_id("https://sport.idnes.cz/clanek") == "idnes.cz"
    assert registry.get_publisher_id("https://idnes.cz/clanek") == "idnes.cz"
    assert registry.get_publisher_id("https://www.bbc.com/sport/x") == "bbc.com"


def test_unknown_subdomains_do_not_count_as_independent_publishers():
    registry = SearchSourceRegistry()

    first = registry.get_publisher_id("https://blog.unknown-example.cz/clanek")
    second = registry.get_publisher_id("https://news.unknown-example.cz/clanek")
    assert first == second == "unknown-example.cz"


def test_publisher_id_handles_multi_part_public_suffix():
    registry = SearchSourceRegistry()

    assert registry.get_publisher_id("https://blog.example.co.uk/x") == "example.co.uk"


def test_publisher_id_keeps_registered_subdomain_entry_stable():
    registry = SearchSourceRegistry()

    assert registry.get_publisher_id("https://isport.blesk.cz/clanek") == "isport.blesk.cz"


def test_official_club_domains_match_real_official_sites():
    registry = SearchSourceRegistry()

    for domain in ("chelseafc.com", "dynamocb.cz", "sfc.cz", "fczbrno.cz", "sparta.cz", "slavia.cz"):
        info = registry.get_info(f"https://www.{domain}/clanek")
        assert info["source_type"] == "official_club", domain
        assert info["authority"] == 1.0


def test_authority_alone_does_not_admit_unrelated_article():
    # TODO bod 6: registrovaná oficiální doména nezaručuje, že dokument pojednává
    # o správném týmu; obsahová kontrola zmínky týmu musí zůstat.
    import asyncio
    from app.search.engine import SearchEngine
    from app.search.models import QuerySpec

    class Client:
        async def search(self, query, language="all", page=1, time_range=None):
            return {
                "results": [
                    {
                        "title": "Chelsea complete signing of striker",
                        "url": "https://www.uefa.com/news/transfer-news",
                        "content": "Chelsea have completed the signing of a new striker today.",
                        "engine": "test",
                        "score": 2.0,
                    },
                    {
                        "title": "Arsenal confirm Saka injury",
                        "url": "https://www.arsenal.com/news/saka-injury",
                        "content": "Arsenal confirmed that Bukayo Saka is injured and ruled out.",
                        "engine": "test",
                        "score": 1.0,
                    },
                ]
            }

    engine = SearchEngine(client=Client())
    results = asyncio.run(
        engine.search(
            QuerySpec(query="Arsenal injuries", language="en"),
            team="Arsenal",
            topic_terms=["injury", "injuries"],
        )
    )

    assert [r.title for r in results] == ["Arsenal confirm Saka injury"]
    engine_diag = engine.last_diagnostics
    assert engine_diag.identity_dropped_samples
    assert "uefa.com/news/transfer-news" in engine_diag.identity_dropped_samples[0]
