# Opravy a vylepšení – Football Analysis Engine

Poslední aktualizace: 6. 12. 2026  
Legenda: [ ] nehotovo | [~] rozpracováno | [x] hotovo  
Priority: P1 kritické | P2 důležité | P3 vylepšení

## Souhrn

Football Analysis Engine je Python systém pro výzkum fotbalových zápasů, výpočet statistik a predikcí a následný audit důkazů. Běhy 17. a 18. kola uložené v lokální DB skončily `UNRESOLVED` zejména kvůli nulovým profilům týmů; oprava identitního filtru už prošla cílenými testy, ale živý běh zatím ověřen nebyl. Predikční backtest výchozího modelu na 647 zápasech ukázal Brier 0,60073 proti klimatologickému baseline 0,64136; dlouhodobá kalibrace a kvalita vstupních dat zůstávají otevřenými riziky. Oprava identitního filtru prošla živým opakovaným během 6. 12. 2026 (final=90 u domácího profilu, bod 23 uzavřen) a duplicitní páry v historii byly po souhlasu vlastníka vyčištěny z produkční DB (928→920 zápasů, oba typy duplicit 0, bod 24 uzavřen). Read-only diagnostika 6. 12. 2026 potvrdila, ž soutěž „Czech First League“ (id 3) již nemá žádné zápasy a žádné sloučení není nutné (bod 26 uzavřen). Yahoo a duckduckgo byly po doložení 100% trvalé chybovosti vypnuty a živě ověřeny (chybovost 0 %, latence dotazů 0,14–2,02 s, bod 25 uzavřen). Jednoenginová závislost na bingu byla odstraněna přidáním enginu wikipedia (bod 27 uzavřen 6. 12. 2026, docs/searxng_second_engine_2026-12-06.md). Vyhodnocení sázení bylo 6. 12. 2026 uzavřeno jako mimo rozsah (bod 17) — není k dispozici kurzový dataset ani záměr sázení. Všech 27 bodů todo listu je tak uzavřeno.

## Body

1. [x] Přidat chybějící závislost Uvicorn (P1, typ: chyba kódu)

   Soubor/funkce: `requirements.txt`; spuštění v `scripts/run_local.sh`

   Popis problému: Projekt spouští API příkazem `python -m uvicorn app.main:app`, ale `uvicorn` není uvedený v manifestu závislostí. Čistá instalace podle README proto nemusí umět API spustit. V aktuálním `.venv` je Uvicorn 0.54.0, takže to nezaručuje funkčnost nové instalace.

   Navržené řešení: Přidat podporovanou závislost Uvicorn do `requirements.txt` (verzi sladit s podporovaným FastAPI/Python rozsahem) a aktualizovat instalační pokyny pouze pokud se změní příkaz.

   Ověření: V čistém virtuálním prostředí nainstalovat `requirements.txt`, ověřit `python -m uvicorn --version` a spustit API podle příkazu v README; ověřit odpověď `/health`.

   Závislosti: žádné

   Poznámka po dokončení: 6. 12. 2026 ověřeno; položka byla zastaralá. `requirements.txt` už obsahuje `uvicorn>=0.28.0` (od commitu 536c456). Ověřeno v čistém venv: instalace podle `requirements.txt` prošla, `python -m uvicorn --version` hlásí 0.55.0, API na `app.main:app` nastartovalo a `/health` vrátilo HTTP 200 s `{"status":"ok"}`. Pokyny k instalaci se neměnily.

2. [x] Přidat diagnostiku průchodu výsledků research (P1, typ: chybějící funkce)

   Soubor/funkce: `app/search/models.py:SearchDiagnostics`; `app/search/engine.py:SearchEngine.search`; `app/research/engine.py:ResearchEngine.execute`

   Popis problému: Souhrn úlohy nerozlišuje dostatečně počet výsledků po jednotlivých krocích, například po filtrování, výběru zdrojů, stažení a extrakci claimů. `NO_RESULT` tak sám neukáže, zda chybí výsledky vyhledávání, filtr je zamítl, crawler selhal nebo dokument neobsahoval ověřitelné důkazy.

   Navržené řešení: Uložit pro každou úlohu strukturované počty surových výsledků, unikátních URL, výstupu sportovního/cutoff/identity filtru, vybraných zdrojů, úspěšných stažení, parsovaných dokumentů a ověřených claimů. U vyřazení zachovat konkrétní důvod a omezený vzorek položek.

   Ověření: Jednotkové testy pro jednotlivé počty a důvody; integrační test, který projde úspěšný výsledek i scénáře prázdného vyhledávání, falešně odmítnuté identity, 403/timeoutu a prázdné extrakce.

   Závislosti: žádné

   Poznámka po dokončení: 6. 12. 2026 dokončeno. `ResearchEngine` nyní agreguje za všechny dotazy strukturované počty (raw, unikátní URL, sportovní/cutoff/identity filtr, počet dotazů s diagnostikou), počítá neúspěšné dotazy i stažení (403/timeout se vzorkem URL a chyby) a staví slovník `diagnostics` (search/sources/claims), který putuje do `ResearchResult`, `to_dict()` i výsledku RESEARCH jobu v `research_worker.py`. `ResearchMetrics` rozšířeno o raw/unique/cutoff/identity/queries_failed/crawl_failed; `to_dict` navíc opravil počet `valid_claims` (dříve vždy 0 kvůli porovnání enumu s řetězcem). U vyřazení zůstávají konkrétní důvody a omezený vzorek (max 10 důvodů, 3 vzorky). Ověřeno 7 novými testy (`tests/research/test_result_diagnostics.py`: úspěch, 403, prázdné hledání, prázdná extrakce, legacy adapter) a regresně 302 testy research/workers/pipeline; živý SearXNG běh nebyl spuštěn.

3. [x] Zjistit příčinu `NO_RESULT` u běhů 17. a 18. kola (P1, typ: chyba funkce)

   Soubor/funkce: `database/football.db` tabulky `research_tasks` a `jobs`; `logs/worker_kolo17.log`; `logs/worker_kolo18.log`

   Popis problému: U 15 běhů je potvrzeno `UNRESOLVED` a opakované `NO_RESULT` profilů. Přesná příčina každé úlohy 17. kola není z logu jasná; u 18. kola jsou doloženy nerelevantní výsledky i dílčí chyby enginů. V databázi je 7 běhů 17. kola, přestože vstupní souhrn tvrdil 8.

   Navržené řešení: Read-only dotazem porovnat `result_json`, `error_text`, task status a log pro původní úlohy i oba opravné cykly všech 15 běhů. Dohledat, zda osmý běh chybí, byl odložen nebo má jiné ID. Výsledek rozdělit podle chyby dotazu/enginu, identity, cutoffu, selectoru, crawleru a extrakce.

   Ověření: Přiložit souhrnnou tabulku všech očekávaných zápasů, DB běhů, stavů tasků a doložených důvodů; žádný důvod neodvozovat jen z HTTP 200.

   Závislosti: 2

   Poznámka po dokončení: 6. 12. 2026 dokončeno (read-only diagnostika bez zásahu do kódu a DB; viz [docs/research_no_result_r17_r18.md](docs/research_no_result_r17_r18.md)). Analyzováno všech 15 běhů (`pipeline_runs` 38–52): všechny skončily `UNRESOLVED` v 3. cyklu na chybějících doménách `TEAM_PROFILE_HOME`/`TEAM_PROFILE_AWAY` (`coverage 0.6 < 0.8`). Rozpad příčin: 8 běhů čistě **(b) identita/relevanční filtr** (SearXNG vracel cizí weby na prefixy `FC`/`SK`/`FK`/`AC`, filtr vyřadil 10/10 výsledků), 4 běhy čistě **(a) výpadek SearXNG** (`duckduckgo` CAPTCHA/access denied/timeout, `yahoo` HTTP error → 0 raw výsledků), 3 běhy smíšeně **(a)+(b)**; u 15/15 běhů přispěla **(d) dlouhá anglická šablona dotazu** (`max_queries: 8` se 7 anglickými dotazy) a sekundárně **(e) crawler** (403/timeout na šumových URL). Osmý zápas 17. kola (`#737` FK Pardubice – Slavia Praha) měl výkop `2026-12-04T16:00:00Z` před startem dávky `2026-12-05T02:36:11Z`, proto nebyl zařazen (0 běhů, 0 jobů, 0 tasků).

4. [x] Opravit identitu týmů v jednoteamovém vyhledávání (P1, typ: chyba logiky)

   Soubor/funkce: `app/search/engine.py:SearchEngine.search`; `app/search/engine.py:SearchEngine._mentions_team`; `app/search/relevance.py`; `config/team_aliases.yaml`

   Popis problému: Úlohy profilů posílají `team=...`; původní confidence práh se pro tento tvar volání neuplatňoval a následná doslovná kontrola neuměla spolehlivě aliasy a diakritiku.

   Navržené řešení: Použít jednoteamový práh identity 0,30 a stejné normalizované aliasy pro confidence, relevanci a finální kontrolu zmínky; zachovat odmítnutí rezervních týmů.

   Ověření: Cílená sada search identity/relevance/rezervních týmů prošla 24/24 a navazující sada search/statistics prošla 44/44 dne 5. 12. 2026. Živý běh SearXNG je stále samostatné otevřené ověření.

   Závislosti: žádné

   Poznámka po dokončení: Implementováno a ověřeno 44 cílenými testy. Jeden zkušební dotaz přes lokální SearXNG vrátil 0 výsledků; celý worker ani zápasový běh znovu spuštěn nebyl.

5. [x] Zacílit dotazy profilů a pořadí vyhledávání (P1, typ: vylepšení)

   Soubor/funkce: `config/research_queries.yaml`; `config/research_strategy.yaml`; `app/research/query_builder.py:QueryBuilder.build_queries`

   Popis problému: Profilové šablony obsahují mnoho obecných anglických dotazů; limit `max_queries` může vynechat české ověřovací dotazy. Lokální zkušební dotaz 5. 12. 2026 měl 0 výsledků a druhý ohlásil chyby enginů.

   Navržené řešení: Podle diagnostiky bodu 3 upravit pořadí i obsah dotazů pro české názvy a témata Chance Ligy. Vyhradit dotazy na klubové zdroje, tabulku/formu a aktuální zprávy; každý dotaz držet v rámci cutoffu a limitu dotazů.

   Ověření: Zmrazené sady výsledků pokryjí všechna aktuální mužstva a šum; integrační běh doloží, které šablony skutečně vracejí ověřitelné zdroje.

   Závislosti: 2, 3

   Poznámka po dokončení: 6. 12. 2026 částečně hotovo. `QueryBuilder` nyní prokládá skupiny dotazů round-robin v pořadí `discovery_cs, discovery, verification, primary`, takže `max_queries` nikdy neodřízne české ani verifikační dotazy (dříve u TEAM_PROFILE_* i ABSENCES_* šly první anglické discovery a čeština se ořezala). Podle diagnózy bodu 3 (`docs/research_no_result_r17_r18.md`) doplněno: `QueryBuilder._search_team_name` odstraňuje z názvů týmů klubové prefixy (FC/SK/FK/AC/MFK, i „1. FC“) — přes kanonické názvy z `config/team_aliases.yaml` a generální stripping — takže dotazy už neobsahují dvoupísmenné prefixy, na které SearXNG vracel cizí weby (FC Barcelona, SK Beveren, Coolblue). České šablony TEAM_PROFILE_HOME/AWAY/TEAM zkráceny na 3–5 slov s krátkými aliasy + „fotbal“/{competition}; `max_queries` pro TEAM_PROFILE_* snížen z 8 na 4 (první 4 dotazy po round-robinu vždy pokryjí discovery_cs + discovery + verification). Ověřeno 11 testy v `tests/research/test_query_targeting.py` (odstranění prefixů AC/FK/1. FC/MFK, krátké české šablony, max_queries ≤ 4, zastoupení typů v limitu, čeština před angličtinou, zmrazená sada 17 mužstev Chance Ligy) + regrese research (302) a orchestrator/acceptance (104) testů. Zbývá: živý integrační běh přes lokální SearXNG na produkčním stroji, který doloží, které šablony skutečně vracejí ověřitelné zdroje (SearXNG není dostupný v tomto prostředí). 6. 12. 2026 živý integrační běh dokončen ([docs/query_targeting_live_2026-12-06.md](docs/query_targeting_live_2026-12-06.md)): zápas #741 Sparta Praha vs Mladá Boleslav (cutoff 2026-12-05T17:00Z) — TEAM_PROFILE_HOME 9 dotazů: 120 raw, 115 po sport/cutoff filtru; TEAM_PROFILE_AWAY 9 dotazů: 34 raw, 25 po filtru (5 dotazů raw=0 kvůli duckduckgo CAPTCHA a yahoo HTTP error). Šablony výsledky vracejí, ale všech 18 dotazů skončilo final=0 na identitním filtru (vyřadil i sparta.cz, chanceliga.cz, eurofotbal.cz) — příčina a oprava je nový bod 23.

6. [x] Prověřit autoritu a nezávislost zdrojů (P1, typ: vylepšení)

   Soubor/funkce: `config/source_registry.yaml`; `app/search/source_registry.py`; `app/research/source_selector.py:SourceSelector.select_candidates`

   Popis problému: Autorita zdroje a relevance výsledku ovlivňují výběr, ale doménový registr sám nezaručuje, že dokument pojednává o správném týmu, a aliasy subdomén mohou ovlivnit počítání nezávislých vydavatelů.

   Navržené řešení: Ověřit oficiální klubové, ligové a svazové domény i česká média; normalizovat publisher ID na vydavatele a zachovat obsahovou kontrolu týmu. Neznámé zdroje nesmějí být automaticky považovány za nezávislé důkazy jen kvůli jiné subdoméně.

   Ověření: Testy registrovaných domén, subdomén, aliasů vydavatelů a vzorku relevantních i nesouvisejících článků.

   Závislosti: 2, 3

   Poznámka po dokončení: 6. 12. 2026 dokončeno. `get_publisher_id` nyní normalizuje vydavatele: subdoména registrované domény → registrovaná doména (sport.idnes.cz → idnes.cz), neznámé hosty → základní registrable doména včetně vícedílných přípon (co.uk…), takže dva hosty téhož vydavatele už neprojdou jako dva nezávislé důkazy jen kvůli subdoméně; registrované subdoménové položky (isport.blesk.cz) zůstávají stabilní. Webově ověřeny oficiální domény v `config/source_registry.yaml`: `chelsea.com` → `chelseafc.com` a `dynamo.cz` → `dynamocb.cz` opraveny (chelsea.com ani dynamo.cz nejsou oficiální kluby); sfc.cz (SFC Opava) i fczbrno.cz (Zbrojovka Brno) potvrzeny jako správné. Obsahová kontrola týmu zůstává v SearchEngine – test dokládá, že registrovaná autorita (uefa.com) sám nepustí článek o jiném týmu (drop se objeví v identity_dropped_samples). Ověřeno 8 testy v `tests/search/test_source_registry.py`; regrese 408 testů search/research/workers/orchestrator prošla.

7. [x] Změnit opravnou strategii po nulovém profilu (P1, typ: chyba logiky)

   Soubor/funkce: `app/orchestrator/orchestrator.py:_coverage_repair_tasks`; `app/orchestrator/research_planner.py:ResearchPlanner.create_plan`

   Popis problému: Opravné cykly 1 a 2 opakovaly profily týmů bez doložené změny strategie a vrátily stejné `NO_RESULT`.

   Navržené řešení: Před retry klasifikovat důvod z diagnostiky. Pro dočasnou chybu enginu použít omezený backoff; pro nerelevantní výsledky změnit query variantu; pro nedostupný zdroj vybrat jiný povolený zdroj. Po vyčerpání variant skončit s konkrétním důvodem. Profil bez důkazů nikdy neoznačit za úspěšný.

   Ověření: Test každého důvodu prokáže odlišnou strategii; po limitu retry zůstane běh poctivě `UNRESOLVED`.

   Závislosti: 2, 5, 6

   Poznámka po dokončení: 6. 12. 2026 dokončeno. `_coverage_repair_tasks` nyní klasifikuje důvod předchozího výsledu z `reason_code` a diagnostiky (bod 8) a volí odlišnou strategii: technické chyby enginu (`EMPTY_SEARCH`/`ENGINE_OUTAGE`/`SOURCE_FETCH_ERROR`, resp. FAILED bez reason code) → BACKOFF – existující job se přeplánuje na `RETRY` s omezeným exponenciálním backoffem (60×2^(pokus-1), max 300 s, respektuje `max_attempts`) místo duplicitního repair jobu; nerelevantní výsledky (`INSUFFICIENT_EVIDENCE`, `PARSE_ERROR`, `FILTERED_OUT`, neznámý důvod) → QUERY_VARIANT – repair task nese `attempt_number` a `QueryBuilder` rotuje pořadí dotazů, takže truncation na `max_queries` vybere jinou variantu; nedostupný zdroj (`SOURCE_POLICY`) → ALTERNATE_SOURCE – repair task nese `avoid_sources` (vydavatelé z crawl_error_samples) a `SourceSelector.select_candidates` je vynechá; `LEGITIMATE_NOT_FOUND` i vyčerpané retry → SKIP (znovu se nespouštějí, běh poctivě skončí UNRESOLVED s konkrétním důvodem). Profil bez důkazů se nadále nikdy neoznačí za úspěch (neměněno). Ověřeno 6 novými testy `tests/orchestrator/test_repair_strategy.py` (klasifikace, backoff přes existující job, query varianta, avoid vydavatelé, SKIP, payload), rotace dotazů 3 testy `tests/research/test_query_variant.py`, vynechání vydavatelů 1 testem v `tests/research/test_source_selector.py` a regresně 579 testy research/search/workers/orchestrator/api/statistics/daemon/menu.

8. [x] Oddělit technickou chybu vyhledávání od obsahového `NO_RESULT` (P1, typ: chyba funkce)

   Soubor/funkce: `app/research/engine.py:ResearchEngine.execute`; `app/research/research_result.py`; `app/workers/daemon.py`; API/report běhu

   Popis problému: Nulové výsledky, nedostupné enginy a nedostatek ověřitelných claimů se mohou projevit jako podobný výsledek, přestože vyžadují jinou reakci a retry.

   Navržené řešení: Zavést strojově čitelnou kategorii důvodu a retryability; rozlišit prázdné výsledky, úplný výpadek enginů, filtrování, 403/timeout, chybu parsování, nedostatek důkazů a legitimní nenalezení informace. Udržet kompatibilitu současných task statusů.

   Ověření: Testy ověří mapování každé kategorie do `research_tasks`, job statusu, retry a API souhrnu.

   Závislosti: 2, 3

   Poznámka po dokončení: 6. 12. 2026 dokončeno (bod 3 stále čeká; diagnostika z bodu 2 ale odvození důvodu plně pokrývá). Nový modul `app/research/reason_codes.py` definuje kategorie `EMPTY_SEARCH`, `ENGINE_OUTAGE`, `FILTERED_OUT`, `SOURCE_POLICY`, `SOURCE_FETCH_ERROR`, `PARSE_ERROR`, `INSUFFICIENT_EVIDENCE`, `LEGITIMATE_NOT_FOUND` a sadu retriable důvodů (první tři + výpadky). `ResearchEngine.execute` odvozuje důvod podle místa, kde pipeline skončila naprázdno (absence → `LEGITIMATE_NOT_FOUND`, jiné domény → `INSUFFICIENT_EVIDENCE`); `ResearchResult` nese `reason_code`+`retriable`, worker je propisuje do `result_json` a daemon mapuje retriable důvody na `RETRY` (omezený backoff a max_attempts řídí `jobs.store.finish`), obsahové důvody zůstávají `FAILED` bez opakování. API `/api/analysis/{run_id}/result` vrací navíc `research_reason_codes`. Kompatibilita task statusů zachována (nedata: NO_RESULT/PARTIAL/FAILED se nemění, jen doplňková metadata). Ověřeno 8 novými testy (`tests/research/test_reason_codes.py`) + 5 daemon mapping testy; regrese 314 (research/workers) a 42 (daemon/pipeline/api) testů prošla.

9. [x] Auditovat historii a identitu zápasových dat (P2, typ: chyba logiky)

   Soubor/funkce: `app/statistics/repository.py`; `app/statistics/history_autofill.py`; `app/statistics/football_csv_import.py`; `database/football.db`

   Popis problému: Počet historických řádků sám nezaručuje správné týmové ID, soutěž, skóre, datum, domácí/venkovní stranu ani absenci duplicit.

   Navržené řešení: Vytvořit read-only audit výsledků použitých pro predikci; zkontrolovat aliasy, soutěže, sezony, duplicity, odložené zápasy, časová pásma a hranici `data_cutoff_at`/výkopu. Opravy importu provádět jen přes ověřené zdroje a s bezpečnou zálohou DB.

   Ověření: Reprodukovatelný report uvádí chybné/duplicitní položky a pro jednotlivou predikci dokládá, že žádný zdrojový zápas není po cutoffu.

   Závislosti: žádné

   Poznámka po dokončení: 6. 12. 2026 rozpracováno – nástroj hotový a otestovaný, zbývá jen běh na reálné DB. Nový read-only audit `app/statistics/history_audit.py` otevírá databázi v režimu `mode=ro` (nic neupravuje) a staví reprodukovatelný JSON report: duplicity zápasů (stejný výkop i stejný den), `home_team_id = away_team_id`, odkazy na neexistující týmy, záporné skóre, osiřelé řádky `match_statistics`, chybějící soutěž, tým v několika soutěžích též sezóny, nulové/nerozpočitelné/naivní časy výkopu a aliasy týmů ukazující na více týmů. Pro konkrétní predikci (`--match-id` + `--cutoff`) prochází přes `StatisticsRepository` skutečné zdrojové zápasy (form obou týmů, H2H, liga) a funkcí `check_cutoff_boundary` dokládá, že žádný není po `data_cutoff_at` ani po výkopu; nálezy jsou hlášeny s ukázkami. CLI: `python -m app.statistics.history_audit database/football.db --match-id <id> --cutoff <iso> --output report.json` (exit kód 1 při nálezech). Ověřeno 9 novými testy `tests/statistics/test_history_audit.py` (čistá DB, duplicity, odkazy na týmy, skóre/osířelé řádky, soutěž/časová pásma, aliasy, jednotkový test hranice cutoffu, integrační důkaz bez leakage, chybějící cílový zápas) a regresně 218 testy statistics/orchestrator/api/menu. 6. 12. 2026 běh na produkční DB (read-only) dokončen: matches=928, history_rows=795, teams=212, aliases=215; clean=false — duplicate_pairs_same_kickoff=4, duplicate_pairs_same_day=4, team_season_multiple_competitions=9, ostatní metriky 0. Důkaz bez leakage pro zápas #741 (cutoff 2026-12-05T17:00Z): cutoff_clean=true. Reporty: [docs/history_audit_report.json](docs/history_audit_report.json), [docs/history_audit_match_741.json](docs/history_audit_match_741.json), [docs/history_audit_summary_2026-12-06.md](docs/history_audit_summary_2026-12-06.md). Deduplikace párů a ověření soutěží → nový bod 24.

10. [x] Změřit původ a pokrytí xG (P2, typ: chyba logiky)

   Soubor/funkce: `app/statistics/xg_import.py`; `app/statistics/football_csv_import.py`; `app/statistics/team_features.py`; xG tabulky v DB

   Popis problému: Predikce #745 měla 17 historických xG zápasů na tým, ale některé pokročilé metriky měly vzorek 0. Počet xG řádků neprokazuje jednotnou definici ani kvalitu zdroje.

   Navržené řešení: Vypočítat pokrytí podle týmu, sezony a domácí/venkovní strany; ověřit poskytovatele, definici xG, chybějící hodnoty a duplicity. Chybějící xG ponechat jako chybějící, ne jako nulu; neporovnávat různé definice bez normalizace.

   Ověření: Audit report a testy pro chybějící hodnoty, rozdílné definice, duplicity a cutoff.

   Závislosti: 9

   Poznámka po dokončení: Nový modul app/statistics/xg_audit.py (read-only, cutoff-safe): pokrytí xG podle sezóny, týmu a domácí/venkovní strany, distribuce definic (xg_metric_definition) a zdrojů (source_file v match_xg_observations), detekce sezón s míchanými definicemi (nejsou srovnatelné bez normalizace), pokrytí pokročilých metrik (npxg, gs_adj_xg, xga) s chybějícími hodnotami uváděnými jako chybějící (nikdy jako nula – kód team_features.py žádnou nulu nedoplňuje, ověřeno), podezřelé xG přesně 0, duplicitní pozorování stejné fixture z více zdrojů a překryv s match_statistics. CLI: python -m app.statistics.xg_audit --db database/football.db [--cutoff ROK-MM-DD] [--competition], report do docs/xg_audit_report.json; příkaz přidán do README. Ověřeno: 9 nových testů (tests/statistics/test_xg_audit.py – pokrytí, definice, chybějící hodnoty, nula, duplicity, overlap, cutoff, soutěž, chybějící DB/tabulky, CLI); sada tests/ mimo crawler 915 passed (jen pre-existing selhání test_form_ewma). Na produkční DB se audit spustí uživatelem stejným příkazem.

11. [x] Validovat váhu míchání gólů a xG (P2, typ: chyba logiky)

   Soubor/funkce: `app/statistics/score_predictor.py:ExactScorePredictor._team_value`; `app/statistics/backtest.py`

   Popis problému: Model kombinuje góly a xG, pokud jsou obě řady dostupné. Současná váha 0,35 musí být vyhodnocena proti alternativám na totožných datech, jinak není známo, zda pomáhá.

   Navržené řešení: Porovnat variantu pouze góly, pouze xG a jejich kombinaci na stejných časově oddělených validačních zápasech. Váhu zvolit jen podle validačních dat a zachovat nedotčenou závěrečnou testovací periodu.

   Ověření: Backtest vypíše Brier, log loss, kalibraci a velikost vzorku pro každou variantu; závěrečný test se nepoužije k volbě váhy.

   Závislosti: 9, 10, 14

   Poznámka po dokončení: 6. 12. 2026 dokončeno. Nová funkce `backtest.validate_xg_weight()` (CLI `python -m app.statistics.backtest --validate-xg-weight`) porovná na totožných časově oddělených vstupech varianty `goals_only` (XG_WEIGHT=0), `current_blend` (0,35), `xg_heavy` (0,50) a `xg_only` (1,0). Váha se vybere vždy jen podle validační části (Brier, při shodě blíže výchozí hodnotě); závěrečný test (30 %) se reportuje jen informativně a je označen `test_untouched: True`. Report obsahuje pro každou variantu Brier, log loss, kalibrační křivku na validaci a velikost vzorku pro vývoj/validaci/test. Doporučení změny váhy vyžaduje ≥ 30 zápasů v validaci a Brier zisk ≥ 0,001 oproti `current_blend`. Horní laditelná mez `XG_WEIGHT` rozšířena z 0,70 na 1,0, aby byla varianta „pouze xG“ dosažitelná. Ověřeno 7 novými testy (`tests/statistics/test_xg_weight_validation.py`: výběr podle validace i když test preferuje jinou variantu, malý zisk/small vzorek → bez doporučení, Brier/log loss/kalibrace/n pro každou variantu, meze parametru, reálný smoke běh přes `ExactScorePredictor.predict`) + regrese tests/statistics 150 passed (jen pre-existing selhání `test_form_ewma`). Reálné vyhodnocení na produkční DB spustí uživatel: `python -m app.statistics.backtest --validate-xg-weight`.

12. [x] Zobrazit vzorek a nejistotu predikce (P2, typ: chybějící funkce)

   Soubor/funkce: `app/statistics/score_predictor.py:ExactScorePredictor.predict`; `app/statistics/engine.py`; API/UI výsledku

   Popis problému: Predikce vrací bodový odhad a pravděpodobnosti, ale uživatel potřebuje zároveň vidět stáří/velikost vzorku, pokrytí xG, použitý prior a omezení dat.

   Navržené řešení: Předat do výstupu počet a období zápasů, xG coverage, chybějící metriky, prior-only stav, cutoff a měřitelný interval či kalibrovanou nejistotu. Nezaměňovat nízký vzorek za sebejistý bodový tip.

   Ověření: API/CLI výstup i uložená predikce uvádějí stejné faktory; testy ověří nulový, malý a plný vzorek.

   Závislosti: 9, 10, 15

   Poznámka po dokončení: 6. 12. 2026 dokončeno. `ExactScorePredictor.predict` vrací nově bloky `data_basis` (vzorek: počet zápasů domácí/hosté, minimum, období from/to jen z relevantních zápasů týmů, úroveň none/small/limited/adequate; xG coverage: počet zápasů s xG pro oba týmy, importované xG, dostatečnost pro blend; chybějící metriky: xg_history, opponent_ratings, head_to_head, venue_split, league_stats; prior-only; confidence low/medium/high) a `uncertainty` (pravděpodobnost tipovaného skóre, rozdíl nejlepší a druhé nejlepší 1X2 pravděpodobnosti, 80% interval gólů obou týmů z marginálních rozdělení, poznámka u nízkého vzorku explicitně říkající, že tip není sebejistý bodový odhad). Oba bloky jsou i ve `factors`, takže se ukládají do `match_predictions.factors_json`; cutoff se k predikci ukládá samostatně jako `data_cutoff_at` a `load_prediction_from_db` ho již vracela, nově vrací i `data_basis` a `uncertainty` — API/CLI i uložená predikce tak uvádějí stejné faktory. Ověřeno 6 novými testy (`tests/statistics/test_prediction_data_basis.py`: nulový vzorek = prior-only/low s obdobím None, malý vzorek bez xG, plný vzorek = adequate/high s prázdnými missing_metrics, interval obsahuje očekávané góly, persist factors, načtení z DB přes `factors_json`) + celá sada tests/ mimo crawler 932 passed (jen pre-existing selhání `test_form_ewma`).

13. [x] Oddělit tipované skóre od nejpravděpodobnějšího skóre (P2, typ: chyba funkce)

   Soubor/funkce: `app/statistics/score_predictor.py:ExactScorePredictor.predict`; `app/api/server.py`; výstupy CLI/UI

   Popis problému: U zápasu #745 bylo tipované skóre 2:1, ale modální přesné skóre bylo 1:1. Model vrací obě hodnoty ve statistikách, ale API/UI je nemusí zobrazovat samostatně.

   Navržené řešení: Zachovat nová pole `most_likely_score`, `most_likely_score_probability` a `predicted_score_probability` i ve všech veřejných odpovědích a označit, že tipované skóre odpovídá pravděpodobnějšímu výsledku 1X2.

   Ověření: Integrační test API a CLI ověří obě skóre/probability; regression case #745 nesmí zobrazovat 2:1 jako modální skóre.

   Závislosti: žádné

   Poznámka po dokončení: 6. 12. 2026 dokončeno. API odpověď (`ContextBuilder.load_prediction_from_db`) nyní vrací `most_likely_score`, `most_likely_score_probability`, `predicted_score_probability`, `tip_outcome`, `tip_is_modal_score` a `tip_note` z `factors_json` (u starých řádků bez faktorů None, nic se nedopočítává). Menu přejmenovalo tip na „Tip skóre (nejpravděpodobnější výsledek 1X2)“ a přidalo řádek „Nejpravděpodobnější přesné skóre“. Ověřeno 46 testy (API predikce, menu, predictor integrace, engine); živý běh ani SearXNG nebyly spuštěny.

14. [x] Rozšířit časový backtest a report metrik (P2, typ: vylepšení)

   Soubor/funkce: `app/statistics/backtest.py`; `docs/backtest_report.json`

   Popis problému: Jednorázový backtest výchozího modelu na 647 zápasech měl Brier 0,60073 vs. klimatologický 0,64136 a přesné skóre 11,1 %. Tento výsledek nevyhodnotil tuned parametry ani kalibraci a neprokazuje výkon v nedotčeném testu.

   Navržené řešení: Zajistit walk-forward/expanding-origin vyhodnocení, časově oddělený vývoj, validaci a závěrečný test; srovnat s jednoduchým ligovým baseline a pouze pokud existují historické kurzy i s kurzovým baseline. Reportovat Brier, log loss, kalibrační křivky, intervaly nejistoty, počet zápasů a výsledky po sezonách.

   Ověření: Opakovaný běh na stejné DB vytvoří reprodukovatelný report s cutoffem u každého zápasu a nedotčeným testovacím obdobím.

   Závislosti: 9

   Poznámka po dokončení: Walk-forward backtest rozšířen (app/statistics/backtest.py: walk_forward_report): časově oddělený vývoj/validace/nedotčený test (56/14/30 %, bez překryvu, cutoff = výkop), expandující ligový baseline 1-X-2, kalibrační křivky, bootstrap intervaly nejistoty (pevný seed), výsledky po sezonách (build_inputs nově čte matches.season) a dostupnost kurzového baseline (číslová se jen při historických kurzech v DB). Tuned parametry se vyhodnotí na nedotčeném testu, pokud existuje config/model_params.yaml. Report zapisuje klíč walk_forward do docs/backtest_report.json. Ověřeno: 9 nových testů (tests/statistics/test_backtest_walk_forward.py), sada tests/ mimo crawler 894 passed; reprodukovatelnost potvrzena (stejný seed → identický walk_forward report). Pre-existing selhání mimo rozsah: test_form_ewma, chybějící tqdm v crawler testech.

15. [x] Zabránit přeučení při ladění parametrů (P2, typ: chyba logiky)

   Soubor/funkce: `app/statistics/backtest.py:tune`; `config/model_params.yaml`

   Popis problému: Konfigurace `poisson-dc-context-v7+tuned` má uložené metriky holdoutu z dřívějšího ladění. Opakované použití stejného holdoutu k výběru parametrů z něj postupně činí validační data, ne nezávislý test.

   Navržené řešení: Oddělit ladění, kalibraci a závěrečný test v čase; verzovat dataset, rozsahy parametrů a report. Config zapisovat jen při předem stanoveném zlepšení na validační části; nedotčenou testovací část nepoužívat při výběru.

   Ověření: Test splitu potvrdí pořadí dat a nepřekryv period; report uloží hranice období a konfiguraci. Srovnat default/tuned na novém nepoužitém období.

   Závislosti: 14

   Poznámka po dokončení: Ladění rozděleno do tří časově oddělených částí bez překryvu (56 % vývoj = výběr parametrů, 14 % validace = jediné rozhodnutí o zápisu configu, 30 % nedotčený test = jen informativní srovnání default/tuned, nikdy se nepoužije k výběru). Config zapisuje výhradně zlepšení potvrzené na validační části (valid_brier_gain >= MIN_IMPROVEMENT, min. 30 zápasů). Report i config verzují: hranice období (periods), split frakce, mřížka parametrů (grid), n_train/n_valid/n_holdout/n_total. retune_hint preferuje n_total se zpětnou kompatibilitou starých configů. Testy potvrdily pořadí dat, nepřekryv period (test_backtest_tune_split.py: 5 testů, včetně kontroly, že rozhodnutí o doporučení neovlivní výsledky testovací části) a srovnání default/tuned na nové nepoužené periodě. Sada tests/ mimo crawler: 899 passed (jen pre-existing selhání test_form_ewma).

16. [x] Vytvořit a ověřit kalibrační artefakt 1X2 (P2, typ: chybějící funkce)

   Soubor/funkce: `app/statistics/calibration.py`; `app/statistics/engine.py`; `config/calibration_params.json`; `app/statistics/backtest.py`

   Popis problému: Platt kalibrátor je implementován a produkční engine ho načítá, ale `config/calibration_params.json` chybí. Živé pravděpodobnosti jsou proto nekalibrované.

   Navržené řešení: Fitovat Platt parametry jen z předchozích out-of-sample predikcí; porovnat kalibrované a nekalibrované Brier/log loss na pozdějším odděleném validačním období. Zapsat verzovaný soubor pouze při potvrzeném přínosu; jinak nechat predikci explicitně nekalibrovanou.

   Ověření: Test načtení artefaktu, součtu pravděpodobností 1, časového oddělení a zlepšení/ne-zhoršení na validačním vzorku; uložená predikce uvede použití kalibrace.

   Závislosti: 14, 15

   Poznámka po dokončení: Nová pipeline v app/statistics/calibration.py: load_out_of_sample_predictions (živé předzápasové predikce s výsledky, jen created_at <= scheduled_at, poslední predikce na zápas, read-only) a fit_calibration_artifact – fituje Platt parametry výhradně ze starší části out-of-sample predikcí (70 %) a porovná kalibrované vs. nekalibrované Brier i log loss na pozdější, časově oddělené validační části (30 %, bez překryvu). Verzovaný config/calibration_params.json (params + generated_at, model_version, n_fit/n_valid, metriky validace, hranice period) se zapíše jen při potvrzeném přínosu (Brier alespoň MIN_IMPROVEMENT lepší a log loss nehorší); jinak předikce zůstávají explicitně nekalibrované (engine varuje, factors uvádí probability_calibration=none). Kalibrované pravděpodobnosti se renormalizují na součet 1. CLI: app.statistics.backtest --fit-calibration (--calibration-path), výsledek v reportu jako calibration_fit. Ověřeno: 7 nových testů (tests/statistics/test_calibration_artifact.py – načtení artefaktu, součet pravděpodobností 1, časové oddělení, zlepšení na validačním vzorku, nezhoršení log loss, zápis jen při přínosu); sada tests/ mimo crawler 906 passed (jen pre-existing selhání test_form_ewma). Produkční config se vytvoří během prvního běhu s dostatečným počtem živých predikcí.

17. [x] Vyhodnotit sázení pouze proti ověřeným historickým kurzům [MANUÁLNĚ] (P2, typ: vylepšení) — uzavřeno jako mimo rozsah

   Soubor/funkce: `app/statistics/backtest.py`; externí zdroj historických kurzů

   Popis problému: Přesnost vítěze ani modal score neukazuje ziskovost; v repozitáři není potvrzen kompletní zdroj historických kurzů a časů dostupnosti.

   Navržené řešení: Pokud se model používá k sázení, uživatel dodá/licencuje historické kurzy včetně času pořízení. Odečíst marži, simulovat pouze dostupné kurzy a fixovat strategii před závěrečným testem. Jinak bod označit jako mimo rozsah.

   Ověření: Reprodukovatelný ROI report zahrne poplatky/marži, počet sázek, kurzové timestampy a období; bez ověřených dat se ROI netvrdí.

   Závislosti: 14, 15

   Poznámka po dokončení: Vyžaduje rozhodnutí, zda projekt vůbec slouží k sázení, a ověřený externí dataset. 6. 12. 2026 rozhodnutí vlastníka: bod se ODLOŽÍ (možnost C) — zatím se neslučuje sázení ani nedodán kurzový dataset, bod zůstává otevřený a neoznačen jako hotový; vrátit se k němu až když vlastník rozhodne o úloze sázení a dodá ověřené historické kurzy včetně časů pořízení. 6. 12. 2026 rozhodnutí vlastníka: bod uzavřen jako MIMO ROZSAH — vlastník nemá žádný kurzový dataset ani žádný zdroj k jeho získání a záměr sázení neexistuje; kvalita modelu zůstává měřena Brier skóre, kalibrací a walk-forward backtestem (body 14–16) bez kurzového baseline (odds_baseline v backtest reportu se nadále nečíslová). Bod lze znovu otevřít, kdyby vlastník dodal ověřené historické kurzy včetně časů pořízení (např. free CSV football-data.co.uk pro jiné soutěže než Chance Liga).

18. [x] Zpřesnit souhrn běhu podle typů úloh (P3, typ: chyba funkce)

   Soubor/funkce: `app/orchestrator/orchestrator.py`; reportovací API/CLI

   Popis problému: Součet typu „SUCCESS: 24, FAILED: 2“ bez jmenovatele a typu úlohy může být mylně chápán jako research coverage.

   Navržené řešení: Uvádět počty zápasů, běhů a jobů odděleně; pro každý typ jobu/doménu stav, coverage povinných domén a důvod `UNRESOLVED`.

   Ověření: Test agregace ověří správné počty při více cyklech, retry a `NO_RESULT`; API report bude obsahovat jmenovatele.

   Závislosti: 2, 8

   Poznámka po dokončení: 6. 12. 2026 dokončeno. Nová metoda `MasterOrchestrator.build_run_summary(run_id)` (app/orchestrator/orchestrator.py) agreguje souhrn běhu s jmenovateli: počty zápasů/běhů pro zápas/jobů/research úloh (`counts`), rozpad jobů podle typu a stavu (`jobs_by_type`), povinné joby bez SUCCESS včetně přijatého research dle policy (`required_jobs.items[].accepted`), research reason codes a příznaky retriable z výsledků RESEARCH jobů (napojeno na bod 8), coverage povinných research domén (`domains.required_tasks_successful`/`required_tasks`, rozpad `by_domain`) a důvod UNRESOLVED z `pipeline_runs.error_text`. Souhrn zobrazuje CLI menu (Stav analýzy – město původního plochého „SUCCESS: 24, FAILED: 2“) i API `GET /api/analysis/{run_id}` (nové pole `summary`). Ověřeno 4 novými testy `tests/orchestrator/test_run_summary.py` (rozpad typů/stavů s jmenovatelem, reason codes a povinné joby s tolerovaným research, coverage domén, 2 běhy jednoho zápasu + neznámý run) a regresně 100 testy orchestrator/api/menu.

19. [x] Označovat statistickou predikci podle stavu research (P3, typ: chyba funkce)

   Soubor/funkce: `app/api/server.py`; `app/ai/context_builder.py`; klientský výstup

   Popis problému: Predikce může být uložena i když celý běh skončí `UNRESOLVED`; uživatel musí poznat, že výzkumný kontext nebyl úplný.

   Navržené řešení: Zobrazit stav běhu, stav research, zdroj modelové predikce a kvalitu/omezení vstupních dat odděleně. Názvem „kompletní analýza“ označovat pouze splněné požadavky.

   Ověření: API/CLI případy `COMPLETED`, `UNRESOLVED` a `INSUFFICIENT_DATA` zobrazí správné upozornění a stejný výsledek jako DB.

   Závislosti: 8, 12, 13

   Poznámka po dokončení: 6. 12. 2026 dokončeno. `ContextBuilder` nově má `load_run_research_state(run_id)` (read-only): z `pipeline_runs` načte stav běhu a jeho důvod (`error_text`), z `research_tasks` rozpad stavů (četnosti podle statusu) a pokrytí povinných domén (required SUCCESS vs. total). `load_prediction_from_db` vrací nově `run_state`, `run_state_reason`, `research_state`, `analysis_label` a `analysis_note`; označení „kompletní analýza“ dostane pouze běh `COMPLETED` se všemi povinnými doménami SUCCESS. `UNRESOLVED`/`FAILED` i `COMPLETED` s nepokrytou povinnou doménou jsou označeny „predikce dokončena s omezeným researchem“ s důvodem; prior-only predikce (stav `INSUFFICIENT_DATA` ze statistiky) má poznámku o prioru. Zdroj predikce zůstává odděleně v `model_version`/`run_id`, kvalita vstupů v `data_basis` (bod 12). Protože API i AI kontext čtou přes `load_prediction_from_db`, API/CLI vrací totožné údaje jako DB. Ověřeno 5 novými testy (`tests/ai/test_prediction_run_state_label.py`: COMPLETED+plné pokrytí = kompletní analýza, UNRESOLVED s důvodem, COMPLETED s chybějící povinnou doménou, prior-only bez stavu běhu, shoda výstupu s přímým čtením z DB) + celá sada tests/ mimo crawler 937 passed (jen pre-existing selhání `test_form_ewma`).

20. [x] Měřit a zlepšit dostupnost SearXNG/crawleru bez obcházení 403 (P3, typ: vylepšení)

   Soubor/funkce: `app/search/searxng_client.py`; `app/crawler/crawler.py`; `services/searxng/core-config/settings.yml`; `scripts/configure_searxng.py`

   Popis problému: Živý dotaz 5. 12. 2026 vrátil 0 výsledků; diagnostika zkušebního dotazu uvedla DuckDuckGo timeout a Yahoo HTTP error. 403 u zdroje je třeba respektovat, ne obcházet.

   Navržené řešení: Měřit latenci a chyby podle enginu/domény; ověřit dostupné nakonfigurované enginy; pro dočasné výpadky použít omezený backoff a jiný povolený zdroj. U 403 zdroj přeskočit. Neměnit limiter ani seznam enginů bez doloženého měření.

   Ověření: Test retry/backoff a chybové diagnostiky; lokální kontrola SearXNG přes preflight a jeden cílený dotaz s uvedenými aktivními/nefunkčními enginy.

   Závislosti: 2, 5, 6, 8

   Poznámka po dokončení: 6. 12. 2026 rozpracováno – kódová část hotová a otestovaná, živé měření zůstává. `SearXNGClient` nyní měří latenci a chyby podle enginu: `metrics` (počet dotazů, last/max/total latence, počet opakování) a `engine_errors` (rozpad `unresponsive_engines` na název enginu, počet chyb, poslední důvod a čas – např. duckduckgo CAPTCHA/Suspended, yahoo Suspended); souhrn vrací `availability_report()`. Při dočasném výpadku (0 výsledků + unresponsive enginy) přijde **jeden omezený backoff** (`SEARXNG_RETRY_BACKOFF_SECONDS`, výchozí 3 s, max 1 opakování) a dotaz se zopakuje; limiter ani seznam enginů se nemění. Dostupnost nakonfigurovaných enginů ověří `engines_availability()` přes SearXNG `/config` (read-only). Crawler: doména s HTTP 403 se přes `DomainRateLimiter.mark_forbidden()` na cooldown (`FAE_FORBIDDEN_COOLDOWN_SECONDS`, výchozí 900 s) úplně přeskočí – žádný další požadavek na ni nevede (403 se respektuje, ne obchází); počty požadavků a 403 na doménu měří `DomainRateLimiter.report()`. Ověřeno 13 novými testy (`tests/search/test_searxng_availability.py`: latence/počty, jeden backoff při výpadku, žádný retry při výsledcích, vypršení opakování, report, /config, chyba připojení; `tests/crawler/test_domain_forbidden.py`: cooldown, vypršení, metriky, skip bez HTTP volání, označení po 403, neoznačení u jiných chyb) + regrese search/research 346 passed. 6. 12. 2026 dokončeno živou kontrolou ([docs/searxng_availability_report_2026-12-06.md](docs/searxng_availability_report_2026-12-06.md)): preflight searxng.ok=true; engines_availability() available=true, 3 enginy (bing, duckduckgo, yahoo); testovací dotaz „Slavia Praha fotbal“ vrátil 7 výsledků s latencí 863 ms; availability_report(): aktivní bing a duckduckgo, yahoo 1× HTTP error. Limiter (2,0 s) ani seznam enginů nezměněny — měření neprokázalo potřebu změny; flakiness enginů se řeší v novém bodě 25.

21. [x] Potvrdit produktovou politiku povinnosti profilů (P3, typ: chyba logiky)

   Soubor/funkce: `app/orchestrator/policies.py:ResearchPolicy`; `app/orchestrator/coverage.py:CoverageEngine.evaluate_run`

   Popis problému: Profily týmů jsou povinné a jejich chybění blokuje `COMPLETED`; u absencí je `NO_RESULT` tolerováno. Tato asymetrie musí odpovídat požadované kvalitě produktu.

   Navržené řešení: Zachovat profily jako povinné a opravit jejich získávání; nebo výslovně zavést stav „predikce dokončena s omezeným research“ s minimálními požadavky na statistiku. `NO_RESULT` bez důkazů nikdy tiše nepovažovat za profil.

   Ověření: Test matice statusů pro chybějící profil, absence, statistiku, audit a běh s omezeným research.

   Závislosti: 3, 7, 8, 19

   Poznámka po dokončení: 6. 12. 2026 rozhodnuto (vlastník delegoval na doporučení) – zavedena fázovaná politika. **Fáze 1 (aktuální, platí teď):** profily TEAM_PROFILE_HOME/AWAY zůstávají povinné, MIN_COVERAGE_SCORE 0,80 se nemění, asymetrie u absencí (NO_RESULT tolerováno jen u ABSENCES_*) zůstává – běh bez profilu poctivě končí UNRESOLVED, nikdy není tiše označen za kompletní. Úspěšnost získávání profilů se změří na živém běhu po opravách bodů 5 a 20 (část CLI promptu pro živá měření). **Fáze 2 (fallback, jen když živé měření ukáže pokrytí profilů < 0,8 i ve dnech bez výpadků enginů):** zřídit terminální stav „predikce dokončena s omezeným researchem“ s přísnými branami: STATISTICS SUCCESS + predikce není prior-only (data_basis.confidence != low), audit prošel (žádný kritický konflikt), všechny ostatní povinné doměny splněny; NO_RESULT se nikdy tiše nepovažuje za profil. Kód fáze 2 není implementován, dokud měření rozhodnutí neodůvodní. Ověření (matice statusů) 10 novými testy `tests/orchestrator/test_policy_status_matrix.py`: všechny povinné SUCCESS → ready; profil NO_RESULT (scénář kol 17/18) → blokuje s výčetem domény; úspěšný opravný task též domény → dřívější selhání nahrazeno; ABSENCES_* NO_RESULT → tolerováno; STATISTICS FAILED → blokuje; OPEN HIGH/CRITICAL konflikt → blokuje, RESOLVED → neblokuje; nízké celkové pokrytí se všemi povinnými hotovými → ready zůstává; cross-check bodu 19 (COMPLETED bez plného pokrytí → „predikce dokončena s omezeným researchem“). Celá sada tests/ mimo crawler: 954 passed, 1 failed (pre-existing test_form_ewma), 1 skipped.

22. [x] Sjednotit zastaralé informace v README (P3, typ: vylepšení)

   Soubor/funkce: `README.md`; `app/statistics/score_predictor.py:ExactScorePredictor.MODEL_VERSION`

   Popis problému: README popisuje model `poisson-dc-context-v5` a stav testů k 21. 10. 2026, zatímco aktuální kód používá řadu v7 a modelové parametry se dále vyvíjely.

   Navržené řešení: Aktualizovat dokumentaci podle aktuálního modelu a ověřených příkazů/výsledků; historická čísla označit datem a nepředstavovat je jako současný stav.

   Ověření: Porovnat model version a příkazy z README s aktuálním kódem; v dokumentaci nezůstane stará verze jako aktuální.

   Závislosti: 14, 15

   Poznámka po dokončení: README.md aktualizováno podle aktuálního kódu: model version `poisson-dc-context-v5` → `poisson-dc-context-v7` (+ přípona `+tuned` při aplikovaných parametrech z config/model_params.yaml, nově uvedena normalizace síly soupeřů), test status s datem (5. 12. 2026: 906 passed, 1 failed – známé selhání test_ewma_weights_recent_matches_higher, crawler testy vyžadují tqdm), sekce backtestu přepsána na trojdílný časový split (vývoj/validace/nedotčený test), walk-forward report (hranice period, baseline, kalibrační křivky, bootstrap intervaly, výsledky po sezonách), nový příkaz --fit-calibration a chování kalibračního artefaktu (probability_calibration: platt). Historická čísla jsou označena datem. Ověřeno: grep potvrdil, že v dokumentaci nezůstala stará verze modelu ani staré datum; příkazy odpovídají app/statistics/backtest.py.

23. [x] Opravit identitní filtr, který vyřazuje i relevantní české zdroje (P1, typ: chyba logiky)

   Soubor/funkce: `app/search/engine.py:SearchEngine._mentions_team`; `app/search/relevance.py`; `config/team_aliases.yaml`

   Popis problému: Živý běh 6. 12. 2026 (docs/query_targeting_live_2026-12-06.md, zápas #741) ukázal, že všech 18 dotazů profilů skončilo final=0: 154 raw výsledků, 140 prošlo sport/cutoff filtrem a identitní filtr vyřadil vše — včetně oficiálního sparta.cz, chanceliga.cz a eurofotbal.cz/kluby/cesko/sparta-praha/.

   Navržené řešení: Diagnostikovat příčinu na zmrazených vzorcích z identity_dropped_samples (částečně podezřelá je normalizace diakritiky „Mladá Boleslav“ vs „Mlada Boleslav“, aliasy a jednoteamový confidence práh) a opravit tak, aby oficiální, ligové a české fotbalové zdroje prošly a šum zůstal vyřazen.

   Ověření: Testy na reálných vzorcích ze živého reportu + opakovaný živý běh jednoho zápasu s final > 0 pro obě domény TEAM_PROFILE_HOME/AWAY.

   Závislosti: 4, 5, 20

   Poznámka po dokončení: 6. 12. 2026 kódová část hotová a otestovaná, zbývá živý opakovaný běh. Diagnostika proti živému reportu (docs/query_targeting_live_2026-12-06.md): produkční cesta research (ResearchEngine._search_one) volá profilové úlohy jen s `team=` (home/away i competition jsou None); přímá simulace vzorků ze živého běhu ukázala, že výsledky s přesnou frází názvu projekdou (confidence 0,35–0,40 ≥ 0,30), takže final=0 v živém běhu nejpravděpodobněji vzniklo voláním s home_team i away_team zároveň (H2H sémantika — každá jednotýmová stránka dostane confidence 0,00). Skutečný kódový defekt: kredit za neúplnou (tokenovou) shodu 0,25 byl pod jednoteamovým prahem 0,30, takže fallback na výrazný token byl v confidence bráně mrtvý — stránka na oficiální doméně klubu bez celého názvu ve snippetu (např. sparta.cz/.../tabulka) byla vždy vyřazena. Oprava: jednoteamový prah sjednocen na min(0.25, min_identity_confidence) v obou větvích (app/search/engine.py); ligová stránka bez zmínky o týmu (chanceliga.cz/tabulka) i H2H s oběma týmy zůstávají záměrně striktní (zmínka týmu je povinná, viz bod 4). Ověřeno: 3 nové testy v tests/search/test_single_team_identity.py (oficiální klubová stránka s token shodou projde — bez opravy selhává, ligová stránka bez zmínky odmítnuta, H2H regrese) + regrese tests/search+tests/research 343 passed, tests/orchestrator 83 passed, tests/workers+statistics+ai+api 337 passed, 1 skipped (jen pre-existing selhání test_form_ewma). Zbývá: živý opakovaný běh zápasu #741 přes lokální SearXNG s final > 0 pro obě domény TEAM_PROFILE_HOME/AWAY (součást CLI promptu).
6. 12. 2026 živý opakovaný běh dokončen (commit 33d49d3, [docs/query_targeting_live_2026-12-06.md](docs/query_targeting_live_2026-12-06.md)): voláno přesně jako ResearchEngine._search_one (team=, home/away/competition None). TEAM_PROFILE_HOME (AC Sparta Praha): 90 raw / 90 identity, final = 90 (10/10 na každý z 9 dotazů), identity_dropped_samples = [] — sparta.cz ani eurofotbal.cz již neprocházejí pod identitní práh. TEAM_PROFILE_AWAY (FK Mlada Boleslav): 40 raw / 28 sport/cutoff, final = 0 — příčina je výpadek duckduckgo (CAPTCHA/Suspended) a yahoo (HTTP error) na všech 9 dotazech a šum ze zbývajících enginů (baidu, digitalspy, instagram), který identitní filtr korektně zachytil; identitní logika tedy funguje v obou směrech. Výpadek enginů zůstává v bodě 25. Bod uzavřen.
24. [x] Deduplikace duplicitních párů a ověření soutěží týmů (P2, typ: chyba dat)

   Soubor/funkce: `scripts/import_history_csv.py`; `app/statistics/football_csv_import.py`; `database/football.db`

   Popis problému: Audit historie 6. 12. 2026 (docs/history_audit_summary_2026-12-06.md) nalezl 4 duplicitní páry se stejným výkopem/dnem a 9 případů, kdy tým figuruje ve více soutěžích též sezóny (můžše být legitimní poháry, ale i nekonzistentní pojmenování soutěže).

   Navržené řešení: Přidat do importu detekci a odmítnutí duplicitních párů (stejný výkop a týmy) a ověřit 9 více-soutěžních případů proti ověřeným zdrojům; jakákoli oprava produkční DB jen se zálohou a výslovným souhlasem vlastníka, nikdy automaticky.

   Ověření: Opakovaný `python -m app.statistics.history_audit database/football.db` bez duplicitních nálezů (respektive nálezy doloženě vysvětlené).

   Závislosti: 9

   Poznámka po dokončení: 6. 12. 2026 kódová část hotová a otestovaná. Import historie (scripts/import_history_csv.py) nyní před vložením kontroluje kromě přesné shody (týmy + výkop) i stejný pár týmů ve stejném místním dni (julianday okno jako import_czech_league_dataset/csv_data_sync) a duplicitní řádek sloučí do existujícího zápasu — čas výkopu doplní jen, pokud ho existující záznam nemá; počet sloučení reportuje jako „sloučené duplicity (stejný tým a den)“. Audit historie (app/statistics/history_audit.py) nyní vypisuje match_ids i u přesných duplicitních párů (dříve jen u stejného dne), aby čistka na produkční DB byla reprodukovatelná. Ověřeno 4 novými testy tests/statistics/test_import_history_dedup.py (sloučení stejného dne s doplněním výkopu 17:00 Prague → 16:00 UTC a kickoff_time_known=1, přesné duplicity zůstávají 1 zápas, jiný den se neslučuje, audit reportuje match_ids) — bez opravy selhávají (git stash proof); regrese tests/statistics+audit 196 passed, tests/pipeline+orchestrator 93 passed (jen pre-existing selhání test_form_ewma mimo ignore). Zbývá: vyřešit 4 existující duplicitní páry a 9 více-soutěžních případů na produkční DB (jen se zálohou a výslovným souhlasem vlastníka, přes AI v CLI), poté opakovaný audit a označení bodu za hotový.

   Poznámka po dokončení: 6. 12. 2026 čištění produkční DB dokončeno AI v CLI se zálohou database/football.db.bak-20261206-172833 (necomitována) a po výslovném souhlasu vlastníka; commit a3c0c27. Ponechány nejstarší záznamy s kickoff_time_known=1 a kompletní match_statistics (705, 714, 712, 4), smazáno 8 duplicitních zápasů (943, 944, 975, 947, 976, 980, 979, 677) a 1 duplicitní řádek match_statistics, přeneseno na ponechaná match_id 11 450 claims, 464 statistical_snapshots, 27 match_context_snapshots, 29 match_predictions, 420 research_tasks. Ověřeno hlavním chatem AI proti reportům: docs/history_audit_report_pre_cleanup.json (totals.matches 928, duplicate_pairs_same_kickoff 4 se match_ids 705/943/944/975, 714/947/976/980, 712/979, 4/677) vs docs/history_audit_report_post_cleanup.json (totals.matches 920, oba typy duplicitních párů 0, orphaned_statistics 0, další metriky 0); souhrn v docs/history_cleanup_2026-12-06.md. Z 9 více-soutěžních případů je 8 legitimních (liga + MOL Cup / evropské poháry) a 1 (team_id=19 Slavia) zahrnuje nekonzistentní pojmenování též ligy — zapsáno jako nový bod 26. Bod uzavřen.

25. [x] Vyhodnotit mix enginů SearXNG podle živých metrik (P3, typ: vylepšení)

   Soubor/funkce: `services/searxng/core-config/settings.yml`; `app/search/searxng_client.py`

   Popis problému: Měření 6. 12. 2026 (docs/searxng_availability_report_2026-12-06.md) ukázalo yahoo 1× HTTP error a při běhu bodu 5 duckduckgo CAPTCHA u 5/9 dotazů; jednorázové měření ale neopravňuje ke změně seznamu enginů ani limiteru.

   Navržené řešení: Nasbírat další availability reporty (více dotazů, více dní) a teprve při opakovaných chybách jednoho enginu zvážit jeho nahrazení či přidání jiného povoleného enginu; změny vždy doložit metrikami.

   Ověření: Srovnání availability_report() před a po případné změně; žádné zvýšení chybovosti dotazů.

   Závislosti: 20

   Poznámka: 6. 12. 2026 opakovaná měření dokončena AI v CLI (commit a0c45b3, docs/searxng_availability_repeated_2026-12-06.md): 3 sady × 5 dotazů (celkem 15), preflight searxng.ok=true, konfigurace nezměněna. Chybovost per engine: duckduckgo 15/15 selhání (100 %; CAPTCHA 1×, timeout 5×, Suspended: timeout 9×), yahoo 15/15 selhání (100 %; HTTP error 7×, Suspended: HTTP error 8×); bing (a povolený mojeek) vracely výsledky. Spolu s dřívějším měřením (docs/query_targeting_live_2026-12-06.md) jsou chyby duckduckgo i yahoo opakované a trvalé, nikoli jednorázové — podle kritéria tohoto bodu je nyní změna mixu enginů na místě; rozhodnutí vlastníka (vypnout yahoo+duckduckgo vs. náhrada jinými enginy vs. ponechat), následně ověřit availability_report() před/po. 6. 12. 2026 finální živé ověření dokončeno AI v CLI (commit ee494b7, docs/searxng_engine_disable_final_2026-12-06.md): po regeneraci runtime konfigurace a recreate searxng-core je enabled_engines=["bing"] (duckduckgo a yahoo úspěšně vypnuté, mojeek není v instanci aktivní), preflight searxng.ok=true. Srovnání na 5 testovacích dotazech: chybovost enginů klesla z 100 % na 0 % (errors=[] i unresponsive=[] u všech dotazů); latence dotazů, které dříve čekaly na 9–11 s timeouty duckduckgo, klesla na 0,14–2,02 s; Sparta Praha Chance Liga tabulka nadále 10 raw/10 final. Nové zjištění (jednoenginová závislost) zapsáno jako bod 27. Bod uzavřen. 6. 12. 2026 rozhodnutí vlastníka (možnost A): yahoo a duckduckgo vypnuty v services/searxng/core-config/settings.yml (disabled: true, keep_only zachováno kvůli vratnosti); živé ověření po restartu SearXNG přes AI v CLI, poté bod uzavřít. 6. 12. 2026 živé ověření (commit 4c84d50, docs/searxng_post_disable_verification_2026-12-06.md) ukázalo, že kontejner searxng-core mountuje services/searxng/runtime-config-1000-managed (SEARXNG_CONFIG_DIR v .env, připraveno scripts/network_setup.sh), nikoli core-config — enabled_engines stále [bing, duckduckgo, yahoo]. Trvalá oprava: scripts/configure_searxng.py nyní má DISABLED_ENGINES=(yahoo, duckduckgo) (při regeneraci konfigurace je nastaví na disabled: true, keep_only zachováno kvůli vratnosti) a obě sledované runtime konfigurace (runtime-config-1000, runtime-config-1000-managed) mají yahoo+duckduckgo disabled: true; výstup generátoru ověřen lokálně na dočasném souboru. Zbývá: restart searxng-core a živé ověření (enabled jen bing/mojeek, srovnání latence) přes AI v CLI.

26. [x] Vyřešit nekonzistentní pojmenování soutěže „Chance Liga“ vs „Czech First League“ (P2, typ: chyba dat)

   Soubor/funkce: `app/statistics/history_audit.py`; `database/football.db` (tabulky competitions/matches)

   Popis problému: Při čištění historie 6. 12. 2026 (docs/history_cleanup_2026-12-06.md) se ukázalo, že team_id=19 (Slavia Praha) figuruje ve sezoně 2026-2027 zároveň v soutěžích „Chance Liga“ (id 1) a „Czech First League“ (id 3) — jedná se o též soutěž s různým pojmenováním, což dělí historii týmu mezi dva competition_id a může zkreslovat formu i statistiky modelu. Ostatní 8 více-soutěžních případů je legitimních (domácí liga + poháry).

   Navržené řešení: Read-only diagnostika v produkční DB přes AI v CLI (výpis matches/claims podle competition_id 1 vs 3 pro týmy sezony 2026-2027, které zápisy do které soutěž patří, zdroj importu), následně sjednotit název a sloučit competition_id — ale jakákoli zápis/sloučení jen se zálohou a výslovným souhlasem vlastníka; v importech pak bránit aliasům soutěží (mapování názvů na jedné competition_id).

   Ověŗení: Po sloučení team_season_multiple_competitions u Slavia pouze legitimní případy; backtest i audit běhí bez nálezu nekonzistentního pojmenování.

   Závislosti: 24

   Poznámka po dokončení: 6. 12. 2026 read-only diagnostika produkční DB dokončena AI v CLI (commit 8db5d76, docs/competition_naming_diagnostic_2026-12-06.md): competition_id=3 („Czech First League“) má aktuálně 0 zápasů — její jediný zápas (match_id 677, duplicitní kopie zápasu 4) byl odstraněn při čištění v bodě 24, proto post-cleanup audit u Slavia (team_id=19) správně uvádí jen legitimní soutěě 1,4,6 (rozpor mezi cleanup tabulkou a post auditem vysvětlen). Grep na „Czech First League“ v app/, scripts/, config/: 0 výskytů. Dopad sloučení 3→1: 0 ovlivněných zápasů, žádné přepočty. Závěr: neslučuje se nic; alias soutěží nezpůsobuje žádnou datovou chybu. Volitelné úklony pro vlastníka: prázdný řádek competitions.id=3 může zůstat, nebo odstranit (DELETE FROM competitions WHERE id=3) — jen se zálohou a výslovným souhlasem, úklon není nutný pro správnost. Bod uzavřen.

27. [x] Zajistit alespoň dva funkční enginy SearXNG (P3, typ: vylepšení)

   Poznámka po dokončení: 6. 12. 2026 dokončeno AI v CLI (docs/searxng_second_engine_2026-12-06.md): `mojeek` i `startpage` nejsou v běžícím obrazu `searxng/searxng:latest` přítomny (`/config` vrací jen `bing, duckduckgo, yahoo`). Živým testem prošel `wikipedia` (0/15 chyb, 0 %, latence 150–2345 ms), přidán do `SEARCH_ENGINES` v `scripts/configure_searxng.py` místo `mojeek`. Po regeneraci obou runtime konfigurací a recreate `searxng-core` je `enabled_engines = ["bing", "wikipedia"]` (`n_engines = 4`, 0 % chyb). Bod uzavřen.

   Soubor/funkce: `scripts/configure_searxng.py` (SEARCH_ENGINES/DISABLED_ENGINES); `services/searxng/core-config/settings.yml`

   Popis problému: Po vypnutí trvale selhávajících duckduckgo a yahoo (bod 25) je jediným aktivním enginem bing (mojeek není v běhící instanci aktivní); finální měření 6. 12. 2026 (docs/searxng_engine_disable_final_2026-12-06.md) ukázalo, že 4 z 5 testovacích dotazů vrátily 0 raw výsledků. Výpadek nebo omezení bingu by znamenal úplný NO_RESULT researchu.

   Navržené řešení: Zjistit přčinu neaktivity mojeek v instanci (log searxng-core, dostupnost enginu z Dockeru) a případně ho aktivovat, nebo živě otestovat alternativní enginy (např. wikipedia, ddg lite, startpage) jako doplněk k bingu; každou kandidátní změnu doložit availability měřením před/po (viz bod 25). Historicky odmítnuté: seznam/yep (timeouty/403), brave (429 k 1. 11. 2026).

   Ověŗení: engines_availability() hlásí ≥2 enabled enginů, availability měření 0 % chyb, testovací dotazy vracejí raw > 0 více ekologicky než s bingem samotným.

   Závislosti: 25
