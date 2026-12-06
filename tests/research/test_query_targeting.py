"""TODO bod 5 – cílení dotazů profilů a pořadí vyhledávání.

České a verifikační dotazy nesmí `max_queries` oříznout; prokládání typů
(round-robin) zajišťuje zastoupení všech skupin v prvních dotazech.
"""
from datetime import datetime

import yaml

from app.research.models import ResearchTask
from app.research.query_builder import QueryBuilder
from app.research.source_policy import SourcePolicy


CUTOFF = datetime(2026, 10, 3, 12, 0, 0)

# Zmrazená sada mužstev Chance Ligy 2026/27 (dostupná v config/source_registry.yaml).
CHANCE_LIGA_TEAMS = (
    "Bohemians 1905", "Baník Ostrava", "Dukla Praha", "Dynamo České Budějovice",
    "Hradec Králové", "Jablonec", "Karviná", "Slovan Liberec", "Mladá Boleslav",
    "Pardubice", "Viktoria Plzeň", "Sigma Olomouc", "Slavia Praha", "Sparta Praha",
    "Teplice", "Zbrojovka Brno", "Slovácko",
)


def _task(home="Sparta Praha", away="Slavia Praha", domain="TEAM_PROFILE_HOME"):
    return ResearchTask(
        task_id=1, run_id=101, match_id=50, domain=domain,
        task_type="NEWS_COLLECTION", description="d", required=True,
        priority=90, data_cutoff_at=CUTOFF, home_team=home, away_team=away,
        competition="Chance Liga", scheduled_at=datetime(2026, 10, 3, 15, 0, 0),
    )


def test_team_profile_queries_within_limit_cover_all_types():
    qb = QueryBuilder()
    task = _task()
    queries = qb.build_queries(task)
    max_queries = SourcePolicy().get_strategy(task.domain).get("max_queries", 8)
    planned = queries[:max_queries]
    types = {q["type"] for q in planned}

    assert types == {"DISCOVERY_CS", "DISCOVERY", "VERIFICATION"}
    assert any("tabulka" in q["query"] for q in planned)
    assert any("zranění" in q["query"] or "suspendace" in q["query"] for q in planned)


def test_absences_limit_keeps_czech_and_verification_queries():
    qb = QueryBuilder()
    task = _task(domain="ABSENCES_HOME")
    queries = qb.build_queries(task)
    max_queries = SourcePolicy().get_strategy(task.domain).get("max_queries", 3)
    planned = queries[:max_queries]
    types = {q["type"] for q in planned}

    assert "DISCOVERY_CS" in types
    assert "VERIFICATION" in types
    assert any("marodka" in q["query"] or "omluvenky" in q["query"] for q in planned)


def test_czech_queries_come_before_english_ones():
    qb = QueryBuilder()
    queries = qb.build_queries(_task())
    first_czech = next(i for i, q in enumerate(queries) if q["type"] == "DISCOVERY_CS")
    first_english = next(i for i, q in enumerate(queries) if q["type"] == "DISCOVERY")

    assert first_czech < first_english


def test_chance_liga_teams_all_get_targeted_queries():
    qb = QueryBuilder()
    for team in CHANCE_LIGA_TEAMS:
        task = _task(home=team, domain="TEAM_PROFILE_HOME")
        queries = qb.build_queries(task)
        assert queries, team
        assert all(team.split()[0] in q["query"] or team in q["query"] for q in queries), team
        assert any(q["type"] == "DISCOVERY_CS" for q in queries), team
        assert any("tabulka" in q["query"] and "Chance Liga" in q["query"] for q in queries), team


def test_no_query_contains_placeholder_none():
    qb = QueryBuilder()
    for domain in ("TEAM_PROFILE_HOME", "TEAM_PROFILE", "ABSENCES_HOME", "GENERAL", "HEAD_TO_HEAD"):
        for q in qb.build_queries(_task(domain=domain)):
            assert "None" not in q["query"]
            assert "null" not in q["query"].lower()


def test_general_match_domain_keeps_both_teams():
    qb = QueryBuilder()
    queries = qb.build_queries(_task(domain="GENERAL"))
    assert queries
    assert any("Sparta Praha" in q["query"] and "Slavia Praha" in q["query"] for q in queries)


def test_two_letter_club_prefixes_removed_from_queries():
    qb = QueryBuilder()
    home_queries = qb.build_queries(_task(home="AC Sparta Praha", away="FK Pardubice", domain="TEAM_PROFILE_HOME"))
    away_queries = qb.build_queries(_task(home="AC Sparta Praha", away="FK Pardubice", domain="TEAM_PROFILE_AWAY"))
    queries = home_queries + away_queries
    assert queries
    for q in queries:
        assert "AC Sparta" not in q["query"], q["query"]
        assert "FK Pardubice" not in q["query"], q["query"]
    assert any("Sparta Praha" in q["query"] for q in queries)
    assert any("Pardubice" in q["query"] for q in queries)


def test_numeric_and_mfk_prefixes_removed_from_queries():
    qb = QueryBuilder()
    home_queries = qb.build_queries(_task(home="1. FC Slov\u00e1cko", away="MFK Karvin\u00e1", domain="FORM_HOME"))
    away_queries = qb.build_queries(_task(home="1. FC Slov\u00e1cko", away="MFK Karvin\u00e1", domain="FORM_AWAY"))
    queries = home_queries + away_queries
    assert queries
    for q in queries:
        assert "FC Slov\u00e1cko" not in q["query"], q["query"]
        assert "MFK Karvin\u00e1" not in q["query"], q["query"]
    assert any("Slov\u00e1cko" in q["query"] for q in queries)
    assert any("Karvin\u00e1" in q["query"] for q in queries)


def test_team_profile_max_queries_reduced():
    policy = SourcePolicy()
    for domain in ("TEAM_PROFILE_HOME", "TEAM_PROFILE", "TEAM_PROFILE_AWAY"):
        assert policy.get_strategy(domain)["max_queries"] <= 4, domain


def test_team_profile_czech_templates_short_with_fotbal_or_competition():
    with open("config/research_queries.yaml", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    for domain in ("TEAM_PROFILE_HOME", "TEAM_PROFILE", "TEAM_PROFILE_AWAY"):
        templates = config[domain]["discovery_cs"]
        for tpl in templates:
            assert len(tpl.split()) <= 5, (domain, tpl)
        assert any("fotbal" in tpl or "{competition}" in tpl for tpl in templates), domain
