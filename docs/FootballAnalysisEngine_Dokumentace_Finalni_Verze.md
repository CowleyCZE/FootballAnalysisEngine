# FootballAnalysisEngine Dokumentace Finalni Verze

> Převedeno 26. 12. 2026 z `DOC/FootballAnalysisEngine_Dokumentace_Finalni_Verze.docx` při sjednocení dokumentace do `docs/` (audit FOO-02). Text je zachován, formátování .docx nikoli; původní soubor zůstává v historii gitu.

FOOTBALL ANALYSIS ENGINE

Technická dokumentace finální cílové verze

Referenční dokument pro další vývoj, testování a integraci systému

Verze dokumentu: 1.0

Stav: cílová specifikace systému; popisuje potvrzené principy a komponenty vycházející z dosavadního vývoje.

Primární databáze: database/football.db

Hlavní orchestrace: MasterOrchestrator

Výzkumné jádro: ResearchEngine

Vyhledávací jádro: SearchEngine + SearXNG

Zdrojové prostředí: lokální Python aplikace, SQLite, FastAPI, SearXNG, HTTP/Playwright crawling

1. Účel systému

Football Analysis Engine je autonomní systém určený k přípravě podkladů pro analýzu fotbalového zápasu. Jeho úkolem je od identifikace konkrétního utkání přes plánování výzkumu, vyhledání a stažení zdrojů, extrakci důkazů a validaci tvrzení až po předání ověřeného kontextu analytické vrstvě.

Základním principem je oddělení získávání faktů od samotné interpretace. Systém nemá vyrábět chybějící data ani nahrazovat důkaz domněnkou. Výsledek výzkumu musí být dohledatelný ke konkrétním zdrojům a časovému cutoffu.

2. Základní princip fungování

1. Uživatel nebo nadřazená aplikace určí zápas.

2. Systém vytvoří Analysis Run a identifikuje domácí/hostující tým, soutěž, termín a cutoff.

3. ResearchPlanner rozdělí výzkum na tematické domény a vytvoří úkoly s prioritou a požadovanými schopnostmi.

4. SearchEngine/SearXNG vyhledá relevantní zdroje.

5. Výsledky se normalizují, deduplikují, ohodnotí podle relevance a autority zdroje a seřadí.

6. Source selector vybere kandidátní zdroje s limitem počtu zdrojů z jedné domény.

7. Crawler stáhne obsah; podle potřeby lze použít HTTP nebo Playwright.

8. Parser a DocumentProcessor odstraní šum a vytvoří strukturovaný dokument.

9. EvidenceExtractor získá relevantní důkazní fragmenty.

10. ClaimBuilder převede důkazy na tvrzení; ClaimValidator je ověří proti cutoffu.

11. ConflictDetector hledá rozpory mezi zdroji.

12. Výzkum se uloží do SQLite včetně dotazů, zdrojů, dokumentů, tvrzení a evidence.

13. AI analytická vrstva pracuje pouze s dodaným kontextem.

14. Audit může vyžádat další výzkum; orchestrátor spustí další cyklus až do limitu.

15. Po splnění podmínek je běh uzavřen jako COMPLETED, případně UNRESOLVED/FAILED.

3. Architektura

Systém je rozdělen na tyto hlavní vrstvy:

API / řídicí vrstva – přijímá požadavek a vrací stav běhu.

Orchestrátor – jediný zdroj pravdy pro životní cyklus analýzy.

Job Queue + Workers – oddělují jednotlivé úlohy a umožňují jejich řízení, obnovu a opakování.

Search – vyhledávání přes lokální SearXNG.

Research – hlubší sběr, crawling, parsing, evidence a claims.

Statistics – statistická data a výpočty.

AI Analysis – interpretace až po přípravě evidence.

Audit – kontrola výsledku a rozhodnutí, zda je nutný další výzkum.

Database – trvalé uložení běhů, úloh, stavu, výzkumu a evidence.

Audit logs / system events – dohledatelnost průběhu.

4. Hlavní komponenty

MasterOrchestrator — app/orchestrator/orchestrator.py — Řídí celý autonomní běh, vytváří joby, sleduje stav, spouští audit a výzkumné cykly.

ResearchPlanner — app/orchestrator/research_planner.py — Převádí identitu zápasu na sadu výzkumných úkolů.

SearchEngine — app/search/engine.py — Unified search pipeline: QuerySpec → SearXNG → normalizace → deduplikace → autorita → relevance → ranking.

SearXNGClient — app/search/searxng_client.py — Komunikuje s lokální instancí SearXNG přes HTTP API.

SearchWorker — app/workers/search_worker.py — Provádí SEARCH job a vrací pouze skutečné výsledky SearXNG.

SearchSourceRegistry — app/search/source_registry.py — Určuje typ a autoritu známých domén.

ResearchEngine — app/research/engine.py — Provádí výzkumný task od query builderu až po validovaná tvrzení.

QueryBuilder — app/research/query_builder.py — Vytváří dotazy podle domény, týmů, soutěže, data a stadionu.

SourceSelector — app/research/source_selector.py — Normalizuje URL, omezuje počet výsledků z domény a skóruje kandidáty.

EngineCrawler — app/crawler/crawler.py — Stahuje webový obsah přes HTTP a podle potřeby Playwright.

HTMLParser — app/parser/html_parser.py — Čistí HTML a vytváří ParsedDocument.

ResearchRepository — app/database/research_repository.py — Ukládá research sessions, queries, source candidates a executions.

5. Výzkumné domény

MATCH_IDENTITY: Ověření identity utkání. | typ=FACT_COLLECTION | capabilities=http_fetch

FORM_HOME: Forma domácího týmu. | typ=STAT_COLLECTION | capabilities=statistics

FORM_AWAY: Forma hostujícího týmu. | typ=STAT_COLLECTION | capabilities=statistics

STATISTICS: Statistická data. | typ=STAT_COLLECTION | capabilities=statistics

HEAD_TO_HEAD: Vzájemné zápasy. | typ=STAT_COLLECTION | capabilities=statistics

ABSENCES_HOME: Absence domácího týmu. | typ=NEWS_COLLECTION | capabilities=http_fetch, browser

ABSENCES_AWAY: Absence hostujícího týmu. | typ=NEWS_COLLECTION | capabilities=http_fetch, browser

EXPECTED_LINEUPS: Předpokládané sestavy. | typ=NEWS_COLLECTION | capabilities=http_fetch, browser

6. Vyhledávání a hodnocení zdrojů

SearchEngine používá QuerySpec s dotazem, jazykem, prioritou, časovým rozsahem a důvodem. SearXNG vrací výsledky, které jsou převedeny do SearchResult.

Normalizace ukládá title, url, content, engine, category, published_at, score a retrieved_at.

Deduplikace vytváří kanonickou URL odstraněním tracking parametrů (např. UTM, fbclid, gclid). Pokud URL není použitelná, lze použít hash obsahu.

Relevance zohledňuje výskyt názvu týmu v titulku a URL, výskyt tematických výrazů, prioritu dotazu a autoritu zdroje. Autorita je omezena na rozsah 0–1 a promítá se do výsledného skóre.

Známé typy autority: official_club=1.0, official_league=1.0, statistical_provider=0.9, major_news=0.8, aggregator=0.5, unknown=0.2.

Aktuálně registrované příklady domén zahrnují sparta.cz, slavia.cz, fcbayern.com, realmadrid.com, premierleague.com, uefa.com, bbc.com, bbc.co.uk, skysports.com, livesport.cz, eurofotbal.cz a ruik.cz.

7. ResearchEngine – výzkumný cyklus

Vytvoření execution/session ID.

Sestavení dotazů QueryBuilderem.

Vyhledání výsledků a jejich uložení do research_queries.

Výběr kandidátních zdrojů.

Crawl každého vybraného URL.

Validace kvality dokumentu.

Extrakce evidence.

Sestavení claims.

Validace claims proti data_cutoff_at.

Detekce a řešení konfliktů.

Uložení claims + evidence.

Výpočet metrik a výsledného ResearchStatus.

8. Datový model

ResearchTask obsahuje task_id, run_id, match_id, domain, task_type, description, required, priority, data_cutoff_at, domácí/hostující tým, soutěž, scheduled_at a attempt_number.

Evidence obsahuje source_url, text_fragment, document_id, published_at a volitelné offsety.

Claim obsahuje subject, predicate, object_value, normalized_value, evidence_list, confidence, status, source_date a případný conflict_group_id.

ResearchStatus: SUCCESS, PARTIAL, NO_RESULT, FAILED, CONFLICTED, BLOCKED.

ClaimStatus: CANDIDATE, VALID, REJECTED, CONFLICTED, SUPERSEDED.

AbsenceStatus: AVAILABLE, DOUBTFUL, UNAVAILABLE, SUSPENDED, INJURED, ILL, RESTED, UNKNOWN.

9. Databáze a auditovatelnost

runs – hlavní běhy pipeline, stav, časy, verze pipeline a config hash.

pipeline_runs – konkrétní stavový běh zápasu, cycle/max_cycles a případná chyba.

pipeline_state_history – historie přechodů mezi stavy.

system_events – systémové události s run_id/job_id/worker_id a JSON payloadem.

research_sessions – výzkumné session.

research_queries – použité dotazy, typ, hash a počet výsledků.

source_candidates – vybrané i odmítnuté zdroje, typ, skóre a důvod.

research_executions – jednotlivé pokusy výzkumných tasků.

claims + evidence – výsledná tvrzení a přesné zdrojové fragmenty.

10. Stavový automat autonomní pipeline

NEW – inicializace.

DISCOVERY – hledání základních zdrojů a plánování.

COLLECTING – crawling zdrojů.

NORMALIZING – normalizace získaných dat.

CALCULATING – příprava statistických podkladů.

ANALYZING – AI analýza.

AUDITING – kontrola výsledku.

RESEARCHING – doplňující výzkum vyžádaný auditem.

REANALYZING – opakovaná AI analýza po výzkumu.

FINALIZING – kontrola připravenosti k ukončení.

COMPLETED – úspěšně dokončeno.

UNRESOLVED – nelze bezpečně rozhodnout v rámci povolených cyklů.

FAILED – kritická chyba.

11. Řízení auditních cyklů

Audit není pouze logovací krok. Je to rozhodovací brána. Pokud audit vrátí AUDIT_COMPLETE/PASS/OK/COMPLETED a nepožaduje research, běh pokračuje do FINALIZING. Pokud vyžaduje research, orchestrátor přejde do RESEARCHING, založí RESEARCH job a po dokončení spustí reanalýzu. Pokud je dosažen max_cycles, běh končí jako UNRESOLVED.

V implementaci MasterOrchestrator je výchozí struktura pipeline konfigurována přes config/pipeline.yaml; audit_max_cycles je uložen v pipeline_runs.

12. Crawler a zpracování dokumentů

EngineCrawler používá HTTPClient, DomainRateLimiter a HTMLParser. Před crawlingem aplikuje rate limit; pro dynamické stránky je dostupný Playwright v headless režimu. HTMLParser odstraňuje script, style, noscript, iframe, svg, nav, footer a header.

ParsedDocument obsahuje URL, canonical URL, title, description, author, published_at, retrieved_at, language, text, word_count, content_hash a quality_score. Základní kvalita dokumentu roste s délkou vyčištěného textu.

13. API

Analytická API vrstva používá FastAPI router s prefixem /api/analysis.

POST /api/analysis/start – zahájí nový proces analýzy pro zadaný zápas.

GET /api/analysis/{run_id} – vrátí stav běhu a seznam research tasků.

Start musí rozlišit nenalezený zápas (404), nejednoznačný zápas (400) a interní chybu (500).

14. Workers a job queue

Práce je oddělena do jobů. SearchWorker komunikuje se SearXNG a nesmí vytvářet falešné výsledky. MasterOrchestrator podle stavu vytváří SEARCH, CRAWL, STATISTICS, AI_ANALYSIS, AUDIT a RESEARCH joby.

PipelineRecovery obnovuje mrtvé workers a jobs; DependencyScheduler aktualizuje blokované joby. Tím je umožněn autonomní běh bez ručního řízení každého jednotlivého kroku.

15. Konfigurace

config/pipeline.yaml – parametry orchestrátoru, timeouty a auditní cykly

config/research_queries.yaml – šablony výzkumných dotazů podle domény

config/research_strategy.yaml – strategie BASIC/VERIFICATION/DEEP, minimální počet zdrojů a query limit

config/source_registry.yaml – autorita typů zdrojů a registry domén

config/crawler.yaml – nastavení crawleru

16. Výzkumné dotazy

MATCH_IDENTITY: "{home_team} vs {away_team} {competition} {match_date}"

RECENT_FORM: "{home_team} recent results match history"

ABSENCES_HOME: "{home_team} injuries", "{home_team} injury news", "{home_team} unavailable players"

ABSENCES_AWAY: "{away_team} injuries", "{away_team} injury news", "{away_team} unavailable players"

WEATHER: "weather forecast {venue} {match_date}"

17. Bezpečnost a integrita dat

Nikdy nevymýšlet výsledek vyhledávání nebo fakt, který nebyl získán ze zdroje.

Každé významné tvrzení musí mít evidence_list.

Respektovat data_cutoff_at; budoucí informace nesmí kontaminovat analýzu.

Při konfliktu zdrojů nepřepisovat rozpor mlčky; claim musí být označen jako CONFLICTED nebo jinak zpracován validátorem.

Upřednostňovat autoritativní zdroje, ale nepovažovat autoritu domény za důkaz samotný.

Udržovat auditní stopu dotazů, zdrojů, dokumentů, tvrzení a stavových přechodů.

18. Princip AI analytické vrstvy

AI analytická vrstva má být evidence-first. Dostává strukturovaná statistická data, výzkumné claims, evidence a kontext zápasu. Nemá si domýšlet chybějící fakta. Pokud jsou podklady nedostatečné nebo konfliktní, má to být explicitně přiznáno a může být vyžádán další research.

19. Očekávané vlastnosti finální aplikace

Autonomní průchod od požadavku na zápas až po finální analytický výstup.

Deterministické řízení stavu a dohledatelné joby.

Opakovatelnost a možnost recovery po pádu workeru.

Vyhledávání přes lokální SearXNG bez nutnosti komerčního vyhledávacího API.

Deduplikace a ranking výsledků.

Víceúrovňové hodnocení zdrojů.

Časový cutoff pro všechny citlivé informace.

Evidence-first výzkum a validace claims.

Konfliktní informace nejsou skryty.

Auditní cyklus může automaticky vyžádat doplňující výzkum.

Lokální SQLite databáze pro trvalý stav a audit.

API pro spuštění a kontrolu analýzy.

20. Testování a současný ověřený stav

V průběhu vývoje byla provedena integrace SearchEngine a byly opraveny testy relevance. Poslední zaznamenaný běh testů v dodaných výstupech skončil výsledkem 35 passed.

Ověřený testovací příkaz: pytest -q

Vyhledávací testy: python -m pytest -q tests/search

Testy pokrývají mimo jiné normalizaci výsledků, deduplikaci, relevance scoring, source registry a integraci výzkumného enginu. Konkrétní seznam testů se má při dalším vývoji rozšiřovat spolu s každou novou produkční funkcí.

21. Stav současného kódu a pravidlo pro další vývoj

Tento dokument je specifikace cílového systému. Existující implementace je základem, nikoli automatickým důkazem, že každá popsaná funkce je již produkčně dokončena. Při implementaci další funkce je nutné nejdříve ověřit její aktuální stav v kódu a testech.

Nová změna nesmí obcházet orchestrátor, audit, cutoff nebo evidence-first princip. Každá změna musí mít odpovídající test a nesmí rozbít existující pipeline.

22. Referenční tok systému

START → Match Resolver → Analysis Run → Research Planner → SEARCH → NORMALIZE/DEDUP/RANK → CRAWL → PARSE → EVIDENCE → CLAIMS → VALIDATE/CONFLICT → STATISTICS → AI ANALYSIS → AUDIT → pokud je potřeba: RESEARCH → REANALYZE → AUDIT → FINALIZE → COMPLETED.

23. Referenční zdroje této dokumentace

Dokumentace byla sestavena z dosavadních projektových podkladů a výstupů příkazů dodaných v konverzaci, zejména z Vložený text(2).txt až Vložený text(6).txt a vystupy.txt. Popisuje potvrzenou terminologii a architekturu z těchto podkladů; body označené jako cílové vlastnosti jsou specifikací pro další vývoj.

Příloha A – minimální vývojová pravidla

Každý nový worker musí mít jasně definovaný vstup, výstup, stav SUCCESS/FAILED a test.

Každý nový research domain musí mít ResearchTask, query templates a strategii.

Každý nový zdroj musí být klasifikovatelný přes SourceRegistry nebo mít bezpečný fallback unknown.

Každý nový údaj používaný v analýze musí být časově ukotven.

Při změně scoringu relevance musí být upraveny a rozšířeny testy.

Při změně stavového automatu musí být otestovány všechny dotčené přechody včetně recovery a auditních cyklů.

Při změně databázového schématu zachovat zpětnou kompatibilitu nebo připravit migraci.

Produkční analýza nesmí být založena pouze na jediném zdroji tam, kde strategie vyžaduje více nezávislých zdrojů.
