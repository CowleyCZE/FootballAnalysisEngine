# Audit projektu FootballAnalysisEngine (`opravy-todo.md`)

Datum auditu: 10. 12. 2026  
Repozitář: https://github.com/CowleyCZE/FootballAnalysisEngine  
Rozsah: kód v `app/`, `menu.py`, `cli.py`, `ui/`, `scripts/`, konfigurace a testy.

---

## 🔴 Kritické

- [x] **[Search / Identita - app/search/relevance.py]:** Běh 19. kola (10. 12. 2026, runs 133–140, report `docs/live_run_20261210b.md`, commit `f53aeff`) vyvrátil opravu f41e05c na produkci: 915 nových claims mělo sigma-global.com 68, sigmabenelux.com 50, fr.wikipedia.org 80, sigma.bike 34, sigma.nl 24, sigmacoatings.com 5. Reprodukováno lokálně: živý snippet sigma-global.com obsahuje běžné slovo „lineup“ („Explore our lineup of lenses“), které jako jediný slabý token vytvořilo fotbalový kontext → token „sigma“ dostal kredit 0.25 = práh. -> Oprava: dvouúrovňové kontextové tokeny — silné jednoznačné (fotbal, brankar, sestava, gol, ...) stačí samy (včetně tvarů se stejným kmenem: „remizovala“, „sestavou“, „fotbalzpravy.cz“), slabé (match, kolo, lineup, liga, tabulka, ...) musí být přítomny aspoň 2 různé. Regresní testy `tests/search/test_identity_football_context.py` rozšířeny na 10 (produkční snippet s „lineup“, kolo, perfect match, řecké písmeno sigma, 2 slabé tokeny). Lokální reprodukce: všechny falešné domény 0.000 (vyřazeno), reálné fotbalové články 0.250–0.350 (projdou). Regrese 1024 passed, 1 skipped, jen známý fail test_form_ewma. Zbývá: potvrdit na živém běhu (prompt pro AI v CLI odeslán). Živé ověření (11. 12. 2026, runs.id 141, report docs/live_run_20261211c.md, commit d39534f): 95% snížení — fr.wikipedia.org 0 (dříve 80), sigma.bike 0 (dříve 34), ale sigma-global.com 6, sigmabenelux.com 4, sigma.nl 2, sigmacoatings.com 2 (celkem 14 falešných claims). Root-cause potvrzen lokálně na živém obsahu: app/research/relevance_filter.document_mentions_entity pustí crawlerovaný text všech 4 domén (jednoslovná forma „sigma“ z entity_forms není v AMBIGUOUS_TOKENS → bez fotbalového kontextu), přestože dvouúrovňový kontext i identita na textu stránek = 0.0. Pokračuje nový otevřený bod [Research / Identita - relevance_filter].
- [ ] **[Research / TEAM_PROFILE - app/workers/research_worker.py]:** Běh 19. kola (10. 12. 2026, runs 133–140): 6× ERROR v research_worker/research.engine pro TEAM_PROFILE_HOME/AWAY (5× „RESEARCH job selhal před/po engine“, 1× task 1938) — detail chyby není v reportu, potřebný výpis z worker logu / result_json (read-only). Dále 1× WARNING csv_data_sync: `ModuleNotFoundError: No module named 'playwright'` (skript stahni_evropske_pohary.py — vyžaduje instalaci playwright na stroji uživatele, [MANUÁLNĚ]). -> Diagnóza (11. 12. 2026, docs/team_profile_errors_2026-12-10.md, 14 FAILED jobů z runs 133–140): není to kódová chyba TEAM_PROFILE logiky. 4× EMPTY_SEARCH = duckduckgo neodpovídál (v dumpu 64× CAPTCHA, 73× Suspended: access denied — ddg zablokován kvůli objemu 112+ jobů za sebou; bing pak vracel odpad baidu / iZurvive / Gmail / Emirates / ChatGPT, který identitní filtr správně vyřadil → 9× FILTERED_OUT, non-retriable). 1× INSUFFICIENT_EVIDENCE (job 2283, Sparta Praha): crawly šly na spartabikes.com / decathlon.be — kolize značky, stejná třída jako Sigma (řeší bod [Research / Identita - relevance_filter]). Doporučení: hromadné běhy (celé kolo) nezatěžují ddg — dočasně FAE_SEARXNG_ENGINES=bing,wikipedia nebo rozložit běhy v čase; po odpočinku ddg měl run 141 13/13 RESEARCH SUCCESS.
- [x]] **[Research / Identita - app/research/relevance_filter.py / document_mentions_entity]:** Reziduálních 14 falešných Sigma claims (11. 12. 2026, runs.id 141, report docs/live_run_20261211c.md): document_mentions_entity pustí crawlerovaný obsah sigma-global.com / sigmabenelux.com / sigma.nl / sigmacoatings.com, protože jednoslovná forma „sigma“ (entity_forms, ≥ 5 znaků) není v AMBIGUOUS_TOKENS — na úrovni dokumentu se fotbalový kontext nevyžaduje. Ověřeno na živém obsahu všech 4 domén (document_mentions_entity=True, dvouúrovňový kontext=False, identita=0.0). Stejná třída chyby: crawl spartabikes.com / decathlon.be v jobu 2283 (Sparta Praha, TEAM_PROFILE). -> Čeká na rozhodnutí uživatele (pravidlo 5): A) oprava document_mentions_entity (jednoslovné formy vždy vyžadují dvouúrovňový kontext, unifikace s app/search/relevance.py) + doménový blocklist známých nefotbalových Sigma brandů, B) jen oprava na úrovni dokumentů, C) jen doménový blocklist. -> Oprava (11. 12. 2026, rozhodnutí uživatele — varianta A: obojí, commit c308158): 1) "sigma" přidáno do AMBIGUOUS_TOKENS a document_mentions_entity nyní vyžaduje unifikovaný fotbalový kontext (původní fráze ∪ dvouúrovňové tokeny z app/search/relevance.py) pro víceznačné jednoslovné formy — přesněji jen pro formy z AMBIGUOUS_TOKENS, protože zpvříšení všech jednoslovných forem v regresi zahazovalo legitimní stránky typu "Jablonec injury news" bez obecných fotbalových slov (5 selhavých testů). 2) Doménový blocklist: sigma-global.com, sigmabenelux.com, sigma.nl, sigmacoatings.com, sigma.bike přidány do NOISE_DOMAINS v app/search/sport_filter.py — blokace ve sportovním filtrě, source_selectoru i v evidence_extractoru (obranná hloubka proti legacy dokumentům). Ověřeno end-to-end na živém obsahu: všech 5 domén blocked=True, mentions=False, evidence=0; oficiální sigmafotbal.cz prochází (blocked=False, mentions=True). Nové testy: tests/research/test_document_entity_brand_context.py (10) + rozšíření tests/search/test_url_blocklist.py (3). Regrese 1037 passed, 1 skipped, jen známý fail test_form_ewma. Zbývá: živé ověření rerunem match 983 (prompt pro AI v CLI odeslán).
- [ ] **[Logika predikce - app/statistics/score_predictor.py / `predict`]:** Nedávná forma a síla týmu se započítávají vícekrát (exponenciální `FORM_DECAY` v `_team_rates`, následně `FormEngine.calculate_ewma_form` a nakonec `xg_elo` multiplikátor). Extrémní formy se přefukují a predikce se stávají nestabilní. -> Sjednotit vážení formy do jednoho modelu (časový úbytek v `_team_rates` + normalizace na sílu soupeře). Ostatní signály použít jako samostatné vstupy do meta-modelu, nebo jejich váhy optimalizovat společně na log-loss / Brier score.

- [ ] **[Testy - tests/statistics]:** Známé selhání `test_ewma_weights_recent_matches_higher` (README: 1018 passed, 1 failed). Test očekává vyšší váhu pro recentní zápasy, ale implementace EWMA to aktuálně nesplňuje. -> Opravit logiku EWMA ve `FormEngine` nebo upravit očekávání testu podle záměrné specifikace; přidat regresní testy pro okrajové případy (1 zápas, prázdná historie, stejné váhy).

- [ ] **[Research / Pipeline - živé ověření]:** Chybí spolehlivé živé ověření identitního filtru, end-to-end průchodu výsledků SearXNG → crawler → claims a validní kalibrační artefakt `config/calibration_params.json`. Bez toho zůstává research vrstva nespolehlivá (EMPTY_SEARCH / NO_RESULT i při funkčním enginu). -> Provést živé běhy na aktuálních zápasech Chance Ligy, oddělit obsahové `NO_RESULT` od technických chyb, vygenerovat out-of-sample `config/calibration_params.json` a zdokumentovat minimální sadu enginů, které vrací relevantní výsledky. (Původní detailní poznámky archivovány v `docs/archive/TODO-OPRAVY.md` a `docs/archive/TODO_UPRAVY.md`.)

- [ ] **[Závislosti - requirements.txt / crawler testy]:** Crawler testy vyžadují balíček `tqdm`, který není v `requirements.txt`. Při čistém `pip install -r requirements.txt` a `pytest` se ~40 s testů nenačte nebo spadne. -> Přidat `tqdm` do `requirements.txt` (nebo do `requirements-dev.txt`) a ověřit, že `pytest --collect-only` projde bez chybějících importů.

- [ ] **[Edge case - app/orchestrator/orchestrator.py / `get_or_create_match`]:** Při vytváření zápasu se nekontroluje, zda `home_team_id == away_team_id` (stejný tým proti sobě). V menu.py je kontrola, ale API / orchestrátor ji nemá. -> Přidat explicitní kontrolu a vyhodit `ValueError` s jasnou hláškou; sjednotit chování menu i API.

---

## 🟡 Doporučené

- [ ] **[Přesnost tipů - app/statistics/score_predictor.py / `opponent_ratings`]:** Iterativní výpočet síly soupeřů používá pouze hrubé góly bez rozlišení domácí/venkovní výhody a bez časového úbytku (starý zápas má stejnou váhu jako včerejší). -> Nahradit heuristické 3 iterace časově váženým Dixon-Coles MLE odhadem (exponenciální pokles podle dní, např. `exp(-xi * days)`) a oddělenou silou doma/venku.

- [ ] **[Architektura / DRY - app/orchestrator/orchestrator.py]:** Soubor je velmi dlouhý (~58 kB) a mísí vytvoření zápasů, dispatch research tasků, state machine přechody, recovery a team-profile research. -> Rozdělit na menší moduly (`match_factory.py`, `task_dispatcher.py`, `pipeline_lifecycle.py`) a ponechat v `MasterOrchestrator` jen koordinaci.

- [ ] **[Error handling - app/api/server.py / claim_job & job endpoints]:** Při chybě DB nebo neplatném payloadu se vrací generické 500 bez strukturovaného `detail`. Worker pak těžko diagnostikuje problém. -> Sjednotit error response formát (např. `{"error": "...", "code": "..."}`) a u všech endpointů zachytávat `sqlite3.Error` + `ValueError` s HTTP 400/503.

- [ ] **[UX / CLI - menu.py & cli.py]:** Při spuštění analýzy se sice vypíše počet workerů, ale uživatel nevidí, zda pipeline reálně postoupila (žádný krátký polling / „čekám na první job…“). Při selhání research jobů je diagnostika schovaná v detailu jobu. -> Po startu pipeline nabídnout volitelný short-poll (např. 15 s) se stavem jobů; v `show_analysis_results` zobrazit přehlednou tabulku reason_code + počet claims/evidence.

- [ ] **[UX / Srozumitelnost - menu.py / výsledky predikce]:** Výpis „Tip skóre“ a „Nejpravděpodobnější přesné skóre“ může uživatele zmást (1X2 tip vs. modal score). Chybí vysvětlení `prior_only` / `INSUFFICIENT_DATA` v lidské řeči. -> Přidat krátkou legendu a explicitní varování, když je predikce založená jen na prioru nebo malém vzorku (`sample_size` low / `confidence` low).

- [ ] **[Výkon - app/ai/context_builder.py]:** ContextBuilder načítá velké množství claims/evidence do promptu; limity `FAE_AI_MAX_*` existují, ale výchozí hodnoty a chování při překročení nejsou jasně dokumentované pro uživatele 8GB notebooku. -> V README a v logu AI workeru explicitně uvést, kolik claims/evidence bylo oříznuto, a nabídnout env přepínače s rozumnými defaulty.

- [ ] **[Bezpečnost / Konfigurace - app/api/server.py]:** Auth token se bere z `WORKER_API_TOKEN` / `API_SECRET_TOKEN`. Placeholder token je blokován (dobře), ale chybí rate-limiting a jednoduchý CORS/allowlist pro interní endpointy. -> Přidat základní rate limit (např. slowapi) na `/api/analysis/start` a dokumentovat doporučené nastavení pro LAN vs. veřejný přístup.

- [ ] **[Dokumentace - README.md / docs/]:** README je bohatý, ale setup flow je rozptýlený (`docs/COMPLETE_SETUP_RUNBOOK.md`, `docs/NOTEBOOK_SETUP.md`, `init.sh`, `scripts/run_local.sh`). Nový uživatel snadno ztratí pořadí kroků (historie → SearXNG → Ollama → worker). -> Vytvořit jeden „Quick start“ checklist na začátku README s odkazy na detailní runbooky.

---

## 🟢 Drobnosti

- [ ] **[Čitelnost - app/research/engine.py & query_builder.py]:** Logika fallback dotazů a jazykových variant je komplexní a rozptýlená. -> Přidat krátký komentář / docstring u `build_fallback_queries` a u `_search_language` s příkladem očekávaného chování pro českou vs. mezinárodní soutěž.

- [ ] **[Konzistence - app/database/team_identity.py]:** Normalizace názvů týmů je na více místech (menu, orchestrátor, research). -> Centralizovat do jedné funkce a v testech ověřit, že „Sigma Olomouc“ a „SK Sigma Olomouc“ mapují na stejnou identitu.

- [ ] **[Logging - app/workers & orchestrator]:** Některé cesty logují jen `print` nebo minimální logger. Při dlouhém běhu je těžké dohledat, proč job skončil `ACCEPTED_NO_RESULT`. -> Sjednotit logging na `logging.getLogger(__name__)` s úrovní INFO pro lifecycle události a DEBUG pro detaily filtrů.

- [ ] **[UX - menu.py hlavní menu]:** Pořadí voleb a popisky jsou funkční, ale chybí indikace, které volby vyžadují běžící worker. -> U voleb 4/5/6 (spuštění / stav / výsledky) zobrazit krátkou nápovědu „vyžaduje aktivního workera“, pokud heartbeat > 5 min.

- [ ] **[Testovací hygiena - conftest.py]:** Fixture izolace `_ACTIVE_OVERRIDES` je dobrá; ověřit, že všechny testy, které mutují env nebo DB path, po sobě uklízejí (zejména testy, které spouští reálný SearXNG / Ollama mock). -> Projít `tests/` a doplnit `monkeypatch` / `tmp_path` tam, kde ještě chybí.

- [ ] **[gitignore / artefakty]:** V kořeni se mohou objevovat dočasné reporty a CSV z ladění. -> Zkontrolovat `.gitignore` na `docs/cli_report_*.md`, `*.db-journal`, lokální `database/*.db` (pokud nemají být ve verzování) a potvrdit, že `config/model_params.yaml` a `config/calibration_params.json` zůstávají záměrně verzované.

---

## Poznámky k auditu

- Projekt má silnou evidenci-first architekturu, cutoff enforcement a self-correction smyčku – to je výjimečně dobrý základ.
- Většina dříve kritických bugů (None v `_team_value`, mutace model params, N+1 evidence, TOCTOU u job_result, resource leaks v menu, SearXNG klasifikace chyb, fallback dotazy, menu refaktoring do `ui/`, data_cutoff_at default v orchestrátoru) je již opravena (stav k 7.–10. 12. 2026).
- Hlavní zbývající rizika jsou: **dvojité vážení formy**, **nestabilní research kvalita (SearXNG)**, **jeden známý failing test** a **složitost onboardingu**.
- Zdrojový kód zatím neupravuj – počkej na potvrzení, které body implementovat.
