# Audit projektu FootballAnalysisEngine (`opravy-todo.md`)

Datum auditu: 10. 12. 2026  
Repozitář: https://github.com/CowleyCZE/FootballAnalysisEngine  
Rozsah: kód v `app/`, `menu.py`, `cli.py`, `ui/`, `scripts/`, konfigurace a testy.

---

## 🔴 Kritické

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
