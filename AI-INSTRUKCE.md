# AI instrukce – Football Analysis Engine

## 1. O projektu

- Název: Football Analysis Engine.
- Účel: evidence-first systém pro fotbalový research, statistiky a přesné skóre/1X2 predikce, AI syntézu ověřených claimů a audit výsledku. Orchestrace a worker queue používají SQLite; live research používá lokální SearXNG a AI syntéza může používat lokální Ollama.
- Kořen: `/home/cowley/FootballAnalysisEngine`.
- Git: hlavní větev `main`, do které se provádí všechny zápisy (commit + push, bez samostatných větví a pull requestů); aktuálně nakonfigurovaný remote `origin` je `https://github.com/CowleyCZE/FootballAnalysisEngine.git`. V zadání se objevila nejednoznačná popiska „hodiny“, ale cílová URL i lokální remote patří repozitáři FootballAnalysisEngine.
- Technologie: Python 3.12.3 v aktuálním virtuálním prostředí; FastAPI, Uvicorn, Pydantic, HTTPX, Requests, Playwright, BeautifulSoup, PyYAML, Pandas, SQLite a pytest. `requirements.txt` uvádí minimální verze pro část balíčků, ne zamykací soubor. Aktuální verze nainstalovaných balíčků se mohou lišit; ověř je v `.venv`.
- Struktura:
  - `app/api/` – FastAPI server a API vstupní bod `app.main:app`.
  - `app/orchestrator/`, `app/jobs/`, `app/workers/` – stavový automat, orchestrace, SQLite queue a workeři.
  - `app/research/`, `app/search/`, `app/crawler/`, `app/parser/` – vyhledávání, relevance/identity, zdroje, stahování a extrakce evidence.
  - `app/statistics/` – historie, xG, statistiky, backtest, kalibrace a `ExactScorePredictor`.
  - `app/ai/`, `app/audit/` – syntéza a kontrola důkazů, cutoffu a konzistence.
  - `database/` – schéma, lokální SQLite databáze a importovaná CSV data.
  - `config/` – YAML/JSON konfigurace dotazů, zdrojů, aliasů, pipeline a modelu.
  - `scripts/` – start, worker, importy, audit, preflight a pomocné nástroje.
  - `tests/` – testy podle komponent.
  - `docs/` – setup runbook, poznámky, požadavky a backtest report.
- Vstupní body: `app.main:app`; `scripts/run_local.sh`; `scripts/run_worker.py`; `menu.py`; `app.statistics.backtest`; přímý prediktor `run_analysis.py`.
- Neznámé/negarantované: projekt nemá nalezený `pyproject.toml`, `setup.py`, `Makefile`, CI workflow ani samostatnou lint konfiguraci. Build krok pro Python aplikaci není definován.

## 2. Příkazy projektu

Spouštěj z kořene `/home/cowley/FootballAnalysisEngine`.

- Instalace čistého virtuálního prostředí:
  - `python3 -m venv .venv`
  - `.venv/bin/python -m pip install -r requirements.txt`
  - Poznámka: README spouští `python -m uvicorn`, ale `uvicorn` v `requirements.txt` chybí. Před čistou instalací ověř bod 1 v `opravy-todo.md`; v aktuálním prostředí je Uvicorn nainstalován.
- API + lokální worker: `./scripts/run_local.sh`. Skript inicializuje lokální DB a spustí API/worker; používej pouze při záměru spouštět lokální služby.
- API samostatně: `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
- Worker samostatně: `.venv/bin/python scripts/run_worker.py --worker-id worker-1`.
- Preflight: `.venv/bin/python scripts/preflight.py`. Kontrola SearXNG/Ollama se pokouší spojit s lokálními službami; core checks ověřují Python a SQLite.
- Testy dle README: `.venv/bin/python -m pytest`. Pro cílenou kontrolu uveď konkrétní cestu k testům. Nikdy nespouštěj `pytest -q`; uživatel si tento příkaz vyhradil pro sebe. Testy rozlišuj od živého SearXNG/crawler/Ollama E2E.
- Backtest bez zápisu configu: `.venv/bin/python -m app.statistics.backtest --db database/football.db --competition 'Chance Liga' --report /tmp/fae-backtest.json`. Nepoužívej `--write-config`, pokud úkol výslovně nepožaduje změnit modelovou konfiguraci.
- Zdraví API po spuštění: `curl -fsS http://127.0.0.1:8000/health`.
- Build: samostatný build příkaz není definován.
- Lint: samostatný lint příkaz/konfigurace není definována.

## 3. Základní nastavení práce

- Čti vždy aktuální soubory z disku. Neber starší chat, paměť ani zaškrtnutý bod jako důkaz, že kód stále odpovídá.
- Pracuj autonomně a šetři komunikaci. Komunikuj a zapisuj poznámky česky.
- Zápisy publikuj přímo do hlavní větve `main`: commit a `git push origin main`. Nevytvářej samostatné pracovní větve ani pull requesty; před pushem zkontroluj `git status` a `git log --oneline -5`. Pokud push do `main` odmítne ochrana větve, vypiš chybu a požádej uživatele o nastavení (Settings > Branches), nesiluj push.
- Před změnou prohlédni `git status`; zachovej uživatelovy lokální i nesledované soubory. Nemazat ani nepřepisovat data, DB, konfiguraci nebo dokumentaci mimo rozsah příslušného bodu.
- Dodrž striktní cutoff `data_cutoff_at`; nikdy nevkládej budoucí výsledky, nedoložené týmové informace ani vymyšlené důkazy.
- Úspěšný worker/job status není sám o sobě důkazem kvalitní analýzy. Rozlišuj `SUCCESS`, `NO_RESULT`, `FAILED`, `UNRESOLVED`, `INSUFFICIENT_DATA`, skutečné důkazy a kvalitu predikce.

## 4. Postup práce s opravy-todo.md

1. Přečti `/home/cowley/FootballAnalysisEngine/opravy-todo.md` a ověř aktuální kód, testy, DB/logy potřebné pro nejvyšší prioritu.
2. Najdi naposledy označený bod `[x]` nebo `[~]`; ověř jeho funkčnost podle kódu a ověřovacích kroků. Pokud není dokončen, pokračuj v něm; jinak vezmi první `[ ]` podle pořadí priorit a závislostí.
3. Dokonči jen tento bod a jeho přímé nezbytné závislosti. Nové zjištění mimo rozsah zapiš jako samostatný nový bod s prioritou a ověřením.
4. Po změně proveď příslušnou bezpečnou kontrolu. Nikdy nepouštěj `pytest -q`. Při úspěchu změň `[ ]`/`[~]` na `[x]`, aktualizuj datum a vyplň poznámku dokončení; při částečném výsledku ponech `[~]` a popiš přesně, co zbývá.
5. Pokračuj, dokud jsou bezpečně proveditelné body. Pokud je nutná ruční akce, účet, externí data nebo služba, připrav označený eskalační prompt/návod podle sekce 5 a neoznač bod za hotový.

## 5. Eskalace úkolů, které AI sama nezvládne

### PROMPT PRO CLI AI

Použij, pokud úlohu lze provést v terminálu, ale vyžaduje samostatný delší běh. Prompt musí být samostatný, bez závislosti na této konverzaci. Zachyť stdout i stderr a vrať stručný souhrn.

#### Šablona promptu

### PROMPT PRO CLI AI
Pracuj v projektu [ABSOLUTNÍ CESTA]. Nejprve přečti aktuální `opravy-todo.md` a ověř bod [ČÍSLO A NÁZEV]. Zachovej ostatní změny a soubory. Proveď tyto kroky: [KONKRÉTNÍ KROKY]. Ověř úspěch příkazem/chováním: [OVĚŘENÍ]. Zachyť stdout i stderr do [CESTY K LOGŮM]. Aktualizuj pouze odpovídající bod TODO. Vrať stručný výsledek, změněné soubory a obsah logů. Neprováděj [ZAKÁZANÉ AKCE].
### KONEC PROMPTU

#### Příklad pro tento projekt

### PROMPT PRO CLI AI
Pracuj v projektu `/home/cowley/FootballAnalysisEngine`. Přečti `opravy-todo.md` a pokračuj pouze bodem 2 (diagnostika průchodu výsledků research), pokud jsou splněny jeho závislosti. Nejprve ověř `git status` a nic nemaž ani nepřepisuj. Prostuduj aktuální implementaci v `app/search/models.py`, `app/search/engine.py` a `app/research/engine.py`; přidej strukturované počty výsledků po jednotlivých fázích a důvody vyřazení bez změny cutoff pravidel. Přidej cílené regresní testy a spusť jen relevantní testovací soubory, nikdy `pytest -q`. Zachyť stdout i stderr příkazů do `/tmp/fae-research-diagnostics.stdout.log` a `/tmp/fae-research-diagnostics.stderr.log`. Na konci ověř `git diff --check`, aktualizuj bod 2 a datum v `opravy-todo.md`; vypiš stručně změněné soubory, výsledky testů a obsah obou logů. Nespouštěj worker ani živý zápasový běh.
### KONEC PROMPTU

### NÁVOD KROK ZA KROKEM

Použij, pokud akce vyžaduje GUI, fyzické zařízení, přihlášení nebo ruční práci s externí službou. Piš přesná kliknutí, očekávaný výsledek každého kroku, řešení typických problémů a požádej uživatele o výsledek.

#### Šablona návodu

### NÁVOD KROK ZA KROKEM
1. Otevři [APLIKACE/STRÁNKA] a přejdi na [PŘESNÉ MÍSTO]. Očekávej [ZNAK ÚSPĚCHU].
2. Klikni na [TLAČÍTKO/POLOŽKA] a zadej [NECITLIVÝ ÚDAJ NEBO NASTAVENÍ]. Očekávej [VÝSLEDEK].
3. Pokud se objeví [TYPICKÁ CHYBA], postupuj takto: [ŘEŠENÍ]. Pokud krok vyžaduje heslo/token, zadej ho pouze do důvěryhodné aplikace a neposílej ho do chatu.
4. Úspěch potvrď takto: [KONKRÉTNÍ KONTROLA]. Pošli zpět [NECITLIVÝ VÝSLEDEK/CHYBOVOU HLÁŠKU].
### KONEC NÁVODU

#### Příklad pro tento projekt: kontrola API ve webovém rozhraní

### NÁVOD KROK ZA KROKEM
1. Ověř, že lokální API běží. Pokud neběží, otevři terminál v `/home/cowley/FootballAnalysisEngine` a spusť `./scripts/run_local.sh`. V terminálu se má objevit adresa `http://127.0.0.1:8000/health`; při chybě Uvicorn nebo databáze zkopíruj poslední chybové řádky a nepokračuj.
2. Otevři prohlížeč a zadej `http://127.0.0.1:8000/docs`. Má se zobrazit stránka Swagger „Football Analysis Engine“.
3. Rozbal `GET /health`, klikni `Try it out` a pak `Execute`. V sekci Server response očekávej HTTP 200 a JSON zdravotního stavu.
4. Pokud se stránka nenačte, ověř v terminálu, zda API stále běží, a otevři `http://127.0.0.1:8000/health`. Chybu 401 neřeš přidáním náhodného tokenu; `/health` má být veřejný endpoint.
5. Pošli zpět HTTP kód a JSON nebo přesnou chybovou hlášku. Tokeny, `.env` ani jiné tajné hodnoty neposílej.
### KONEC NÁVODU

## 6. Rozhodovací tabulka

| Situace | Postup |
|---|---|
| Čtení/úprava kódu, testu, konfigurace nebo dokumentace v projektu | Zvládneš sám → proveď podle TODO a ověř. |
| Dlouhý terminálový úkol, který lze bezpečně spustit bez tajných údajů a produkčních zápisů | CLI → připrav samostatný prompt pro CLI AI podle sekce 5. |
| GUI, fyzické zařízení, externí účet/služba, ruční výběr dat nebo tajný údaj | Manuálně → připrav návod pro začátečníka; nepožaduj tajné hodnoty v chatu. |

## 7. Komunikační zásady

- Neprodukuj průběžná ani závěrečná shrnutí „co jsem udělal“, pokud si je uživatel nevyžádal. V konverzaci klaď pouze nezbytné otázky; nejdřív hledej odpověď v souborech.
- Neomlouvej se a nevypisuj vnitřní úvahy. Neodhaduj neznámé údaje; označ je jako neznámé nebo eskaluj.
- Prompty a návody předávej jako samostatné kopírovatelné bloky v přesně označených hranicích z této instrukce.

## 8. Pravidla kvality

- Po každé změně ověř funkčnost cíleným testem, spuštěním nebo kontrolou kódu. Nepřeháněj rozsah závěrů: unit test nepředstavuje živý E2E.
- Neměň nic mimo rozsah bodu bez nového zápisu do `opravy-todo.md`.
- Před rozsáhlou nebo rizikovou změnou vytvoř Git commit nebo ověřenou zálohu; necommituj uživatelovy změny.
- Neprováděj destruktivní importy/čistění DB, migrace, změny vzdálených služeb, publikaci ani zápis do produkčního systému bez explicitního požadavku.
- Při práci s DB používej nejprve read-only dotazy. Zálohuj před změnou lokálních historických dat.
- Nikdy nespouštěj `pytest -q`. Preferuj cílené testy dle daného TODO bodu.

## 9. Specifika projektu

- Kanonický tok používá `MasterOrchestrator`, job queue v SQLite a typy úloh `RESEARCH` a `STATISTICS`; ověř aktuální router před změnou API cest.
- Cutoff musí být respektován ve vyhledávání, dokumentech, claimech, statistikách, AI kontextu i auditu. Zápasy po cutoffu nesmějí ovlivnit predikci.
- Jednoteamové a samostatné `TEAM_PROFILE` úlohy mohou mít nullable `match_id`; nezaměňuj chybějící ID za `0`.
- `NO_RESULT` u výzkumu není totéž co nalezená absence hráče a nesmí se automaticky považovat za fakt. Před přijetím tvrzení ověř identitu týmu, zdroj, datum a evidenci.
- `UNRESOLVED` může obsahovat vypočtený statistický tip. Rozliš stav pipeline od existence predikce a uváděj omezení kontextu.
- `config/model_params.yaml` zapisuj jen po doloženém časovém backtestu; `--write-config` mění konfiguraci. `config/calibration_params.json` vytvářej pouze z minulých out-of-sample predikcí s pozdějším odděleným validačním obdobím.
- Aktuální `TODO-OPRAVY.md` a `docs/TODO_OPRAVY.md` jsou starší podklady; aktivní řízení práce je `/home/cowley/FootballAnalysisEngine/opravy-todo.md`. Zachovej jejich stav a neodstraňuj je.
- SearXNG a Ollama jsou lokální volitelné služby; jejich HTTP 200 neprokazuje kvalitu výsledků. U 403 respektuj přístupové omezení, přeskoč zdroj a hledej jiný povolený zdroj.
- Lokální DB, `data/`, logy a nesledované soubory mohou obsahovat uživatelova data. Zachovej je; než čistíš, slučuješ nebo znovu importuješ, ověř zálohu a závislé záznamy.
