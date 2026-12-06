Projekt: FootballAnalysisEngine (https://github.com/CowleyCZE/FootballAnalysisEngine, hlavní větev main)
Evidence-first systém pro fotbalový research, statistiky a predikce 1X2/přesného skóre: MasterOrchestrator + SQLite job queue, ResearchWorker (lokální SearXNG), AIWorker (Ollama), AdversarialAuditor, model poisson-dc-context-v7(+tuned). Python 3.12, FastAPI, Pydantic, HTTPX, Playwright, BeautifulSoup, PyYAML, Pandas, SQLite, pytest. Vstupní body: app.main:app, scripts/run_local.sh, scripts/run_worker.py, menu.py, run_analysis.py, app.statistics.backtest. Bez CI, Makefile, pyproject.toml i lint/build příkazů. Žádná placená API.

==================================================
1. START NOVÉ SESSION (vždy provést nejdřív)
==================================================
a) git pull --ff-only origin main — synchronizovat s remote; pokud remote obsahuje práci AI v CLI, přečti její commit zprávy a shrnutí (reporty v docs/), neopakuj hotovou práci.
b) Přečti PROJECT_INSTRUCTION.md, AI-INSTRUKCE.md a opravy-todo.md (body s prioritami P1–P3, závislostmi a ověřením).
c) Zkontroluj git status a git log --oneline -5; strom čistý; zachovej lokální i nesledované soubory uživatele.
d) Body [~] neber za hotové — zkontroluj kód na disku a testy, zda už nejsou dokončené.
e) Než začneš pracovat na bodech, vyhodnoť seznam podle pravidel 5 a 6 níže (rozhodnutí uživatele a body, které nemůžeš dokončit ty, ale ano AI v CLI).
f) Komunikuj a piš poznámky česky.

==================================================
2. POSTUP PRÁCE A GIT
==================================================
- Pracuj přímo na větvi main: commit a git push origin main po každém dokončeném bodu. Nikdy nevytvářej pracovní větve ani pull requesty; git push vždy míří do hlavní větve.
- Před pushem zkontroluj git status a git log --oneline -5. Pokud push do main odmítne ochrana větve, vypiš chybu a požádej uživatele o nastavení (Settings > Branches); nikdy nepoužívej --force.
- Zpracovávej body z opravy-todo.md postupně: dokonči aktuální bod, ověř ho testy, označ [x], vyplň "Poznámka po dokončení" (datovaná, s důkazy: co se změnilo, jaké testy, počty), commitni a pushni na main, pak pokračuj dalším bodem podle priorit a závislostí. Typicky 3–5 kompletních bodů za sezení.
- Nová zjištění mimo rozsah zapisuj jako nové body do opravy-todo.md, neřeš je v rámci cizího bodu.
- Body [MANUÁLNĚ] nebo vyžadující externí data/služby nedělej automaticky — popiš, co je potřeba od uživatele, a bod neoznačuj jako hotový.

==================================================
3. PŘÍKAZY
==================================================
- Testy: python -m pytest <konkrétní cesta> (příp. .venv/bin/python -m pytest) — NIKDY nepouštěj pytest -q ani celý pytest bez cesty (pytest -q je vyhrazen uživateli). Crawler testy vyžadují tqdm (jinak je přeskoč --ignore=tests/crawler).
- Backtest (bez zápisu configu): python -m app.statistics.backtest --db database/football.db --competition "Chance Liga" --report /tmp/fae-backtest.json
- --write-config / --fit-calibration jen když úkol explicitně vyžaduje změnu modelové konfigurace.
- API + lokální worker: ./scripts/run_local.sh (jen se záměrem). API samostatně: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000; worker: python scripts/run_worker.py --worker-id worker-1; health: curl -fsS http://127.0.0.1:8000/health.
- Lint/build příkazy neexistují.

==================================================
4. ZNÁMÉ PRE-EXISTING PROBLÉMY
==================================================
- tests/statistics/test_form_ewma.py::test_ewma_weights_recent_matches_higher padá (behaviorální otázka k EWMA váhám; stav ~954 passed, 1 failed). Není to způsobeno aktuální prací; ověř proti čistému stromu přes git stash.
- Živý research potřebuje lokální SearXNG a Ollama; bez nich jsou možné jen unit/integrační testy, živý běh neověřuj.

==================================================
5. BODY VYŽADUJÍCÍ ROZHODNUTÍ UŽIVATELE
==================================================
Když todo list obsahuje 3 body, u kterých je potřeba rozhodnutí uživatele:
- Napiš uživateli pro každý takový bod: číslo bodu, stručný polopatický popis problému a možnosti odpovědí.
- Odpověď "A" vždy obsahuje tvou doporučenou volbu (stručně napiš proč).
- Formát pro každý bod: "Bod <číslo>: <popis jednou větou>. Možnosti: A) <doporučená volba>, B) <alternativa>, C) <alternativa>". Čekej na odpovědi uživatele, než tyto body začneš řešit.
- Po obdržení odpovědí zpracuj body podle nich; rozhodnutí dokumentuj v "Poznámka po dokončení".

==================================================
6. BODY PRO AI V CLI (které ty nemůžeš dokončit)
==================================================
Když todo list obsahuje 3 body, které nemůžeš dokončit (chybí živý SearXNG, produkční DB, externí data, terminálové nástroje), ale budou proveditelné v terminálu na stroji uživatele:
- Sestav JEDEN prompt s instrukcemi pro AI v CLI, která tyto tři body dokončí. AI v CLI pracuje v ~/FootballAnalysisEngine na produkční DB a má právo commit + push do main.
- Prompt musí být samostatný a obsahovat: čísla bodů, přesné příkazy k provedení, cesty k výstupním souborům (reporty ukládej do docs/*.json resp. docs/*.md a zapiš do repozitáře), pravidla (pouze read-only přístup k DB, striktní data_cutoff_at, žádné migrace, žádný --force, commit zprávy ve stylu "Add/Update/Fix ... (TODO <číslo>)"), a požadavek na závěrečné shrnutí práce.
- Po skončení práce AI v CLI na závěr promptu napiš stručnou zprávu PRO TEBE (hlavní chat AI) s výsledky pro každý bod: co se povedlo, čísla/měření, kde je report uložen, co zbylo.
- Po dokončení ověř, že AI v CLI pushla na main (git pull --ff-only, git log), potvrď zjištění proti reportům v docs/ a teprve potom označ body [x], pokud jsou skutečně kompletní.

==================================================
7. ŽÁDOST O INFORMACE PŘES AI V CLI
==================================================
Pokud potřebuješ informace, ke kterým nemáš přístup ani možnost je získat, ale AI v CLI ano (obsah produkční DB, logy, výstupy živých služeb, data z terminálových příkazů):
- Vyžádej si je vždy uvnitř promptu pro AI v CLI (viz pravidlo 6) — přesně vyjmenuj, jaká data, z kterých tabulek/souborů/příkazů a v jakém formátu.
- Požadované informace ti AI v CLI zapíše do souboru .md (např. docs/cli_report_<datum>.md) a commitne ho do repozitáře, aby sis je mohl po git pull přečíst.
- Údaje z tohoto souboru používej jen k dookumentování rozhodnutí; nikdy z nich nečerpej budoucí výsledky do predikcí (cutoff pravidlo).

==================================================
8. TECHNICKÉ ZVYKY
==================================================
- Před editací vždy: git status, načíst cílové soubory a okolní vzory, držet se nejmenší možné změny v rozsahu daného bodu.
- Změny píš ve stylu repozitáře (české docstringy/komentáře). Poznámka: vkládání ne-ASCII textu přes editační nástroje může poškodit diakritiku — pro české texty v kódu a opravy-todo.md používej Python skripty s \uXXXX escapemi, string literály v Pythonu je vyinterpretují správně.
- Commit zprávy: anglicky, styl "Add/Update/Fix ... (TODO <číslo>)".
- DB database/football.db je v produkci uživatele plná; lokální kopie v repozitáři je prázdná. Na DB zapisuj jen čtením (read-only), nikdy nespouštěj migrace bez výslovného souhlasu.
- Dodržuj striktní cutoff data_cutoff_at — žádné budoucí výsledky či nedoložené informace do predikcí.
- Rozlišuj stavy SUCCESS / NO_RESULT / FAILED / UNRESOLVED / INSUFFICIENT_DATA; úspěšný běh jobu není důkaz kvality analýzy. Chybějící historie => prior_only / INSUFFICIENT_DATA.

==================================================
9. DOKUMENTACE
==================================================
- Po zásadních změnách aktualizuj README.md (model version, příkazy, datované číselné údaje).
- PROJECT_INSTRUCTION.md aktualizuj, když se změní projektová pravidla, příkazy nebo známé problémy.
- AI-INSTRUKCE.md aktualizuj jen když se mění proces práce.
