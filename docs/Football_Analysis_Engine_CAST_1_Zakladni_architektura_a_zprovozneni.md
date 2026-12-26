# Football Analysis Engine CAST 1 Zakladni architektura a zprovozneni

> Převedeno 26. 12. 2026 z `DOC/Football_Analysis_Engine_CAST_1_Zakladni_architektura_a_zprovozneni.docx` při sjednocení dokumentace do `docs/` (audit FOO-02). Text je zachován, formátování .docx nikoli; původní soubor zůstává v historii gitu.

FOOTBALL ANALYSIS ENGINE

ČÁST 1 — ZÁKLADNÍ ARCHITEKTURA A ZPROVOZNĚNÍ PROJEKTU

Praktický instalační a implementační návod pro notebook + Samsung Galaxy Note 9

CÍL ČÁSTI 1: vytvořit čistý, testovatelný základ systému — projekt, Python prostředí, Git, adresářovou strukturu, konfiguraci, FastAPI server a první SQLite databázi.

## 1. Co musí být po dokončení této části hotové

Na konci ČÁSTI 1 musí na notebooku existovat základní serverová kostra Football Analysis Engine. Teprve na tuto kostru budou v dalších částech připojeny worker pro Note 9, fronta úloh, SearXNG, crawlery, statistika, AI a audit.

Python 3 a ověřené virtuální prostředí .venv.

Git repozitář s prvním commitem.

Základní projektová struktura.

Konfigurační soubor config/pipeline.yaml.

FastAPI server dostupný lokálně.

Health endpoint a testovací heartbeat endpoint.

SQLite databáze database/football.db.

Skript pro inicializaci databáze.

Základní spouštěcí skript run_analysis.py.

Jednoznačný checkpoint, podle kterého poznáme, že ČÁST 1 je splněna.

## 2. Základní architektura

Konečný systém bude stavový analytický pipeline. Jednotlivé vrstvy se nebudou přesvědčovat navzájem „pocitem“, ale budou si předávat konkrétní úlohy, data a výsledky.

USER → ORCHESTRATOR → JOB QUEUE → NOTEBOOK WORKER + NOTE 9 WORKER → SOURCE ENGINE → RAW DATA → PARSER → SQLITE → STATISTICS → AI → AUDIT → REPORT

Notebook je hlavní řídicí a analytický uzel. Note 9 bude sekundární worker. Tím se odděluje těžší centrální práce od paralelních lehčích úloh.

## 3. Role zařízení

Notebook

Samsung Galaxy Note 9

Hlavní orchestrátor a API server.

Termux jako pracovní prostředí.

Centrální SQLite databáze.

Autonomní Python worker.

SearXNG a source registry.

Paralelní scraping a parsing.

Náročnější crawling a Playwright.

OCR a preprocessing.

Statistické výpočty.

Lokální cache a dočasné výsledky.

Hlavní lokální AI model.

Heartbeat vůči notebooku.

Adversarial audit a reporty.

Automatické převzetí další úlohy z fronty.

Záloha a archivace.

Lehčí AI úlohy jen podle skutečného výkonu zařízení.

## 4. Síťová komunikace

Preferované propojení je přes stejnou domácí Wi‑Fi/LAN. Notebook bude poskytovat lokální HTTP API přes FastAPI a Note 9 se k němu později připojí jako worker.

NOTEBOOK  →  FastAPI  →  HTTP/LAN  ←  Note 9 worker

V této části zatím neřešíme veřejné vystavení serveru na internet. Nejprve ověříme lokální provoz na notebooku.

## 5. Proč teď nepřidáváme všechny komponenty

Systém má být stabilní a odladitelný. Proto v této části instalujeme pouze základní běhové komponenty. Playwright, SearXNG, Ollama/llama.cpp, scikit-learn a další těžší části přijdou až v okamžiku, kdy je budeme potřebovat. Tím se zmenší počet možných zdrojů chyb.

## 6. KROK 1 — ověření operačního systému

Win + R → cmd. Potom spusť:

systeminfo | findstr /B /C:"OS Name" /C:"OS Version" /C:"System Type"

## 7. KROK 2 — ověření Pythonu

V CMD spusť:

python --version

py --version

## 8. KROK 3 — ověření Gitu

V CMD spusť:

git --version

## 9. KROK 4 — vytvoření hlavního adresáře

Vytvoř kořen projektu:

mkdir C:\FootballAnalysisEngine

cd /d C:\FootballAnalysisEngine

cd

## 10. KROK 5 — inicializace Gitu

V kořeni projektu spusť:

git init

git status

## 11. KROK 6 — vytvoření .gitignore

V kořeni projektu vytvoř soubor .gitignore a vlož následující obsah:

# Python__pycache__/*.py[cod]*.pyo# Virtual environment.venv/venv/env/# IDE.vscode/.idea/# Database*.db*.db-shm*.db-wal# Logslogs/*.log# Raw datadata/raw/*data/cache/*data/processed/*# Temporary files*.tmp*.temp# OSThumbs.db.DS_Store

## 12. KROK 7 — vytvoření virtuálního Python prostředí

python -m venv .venv

## 13. Aktivace prostředí

Windows CMD:

.venv\Scripts\activate

PowerShell:

.venv\Scripts\Activate.ps1

Po aktivaci musí být na začátku příkazové řádky uvedeno:

(.venv) C:\FootballAnalysisEngine>

## 14. KROK 8 — aktualizace pip

python -m pip install --upgrade pip

pip --version

## 15. KROK 9 — instalace základních balíčků

pip install fastapi uvicorn httpx pyyaml

pip install beautifulsoup4 lxml

pip install pandas numpy

Na konci této části neinstaluj další těžké komponenty jen „pro jistotu“.

## 16. KROK 10 — kontrola instalace

python -c "import fastapi, uvicorn, httpx, yaml, bs4, lxml, pandas, numpy; print('OK')"

Správný výsledek:

OK

## 17. KROK 11 — vytvoření adresářové struktury

Výsledná struktura bude připravena takto:

C:\FootballAnalysisEngine│├── app│   ├── __init__.py│   ├── api│   │   └── __init__.py│   ├── orchestrator│   │   └── __init__.py│   ├── workers│   │   └── __init__.py│   ├── search│   │   └── __init__.py│   ├── crawler│   │   └── __init__.py│   ├── parser│   │   └── __init__.py│   ├── statistics│   │   └── __init__.py│   ├── ai│   │   └── __init__.py│   ├── audit│   │   └── __init__.py│   └── reports│       └── __init__.py│├── database├── data│   ├── raw│   ├── processed│   ├── cache│   └── exports├── config├── prompts│   ├── researcher│   ├── statistician│   ├── analyst│   ├── auditor│   └── synthesis├── reports├── logs├── tests├── scripts├── .gitignore└── run_analysis.py

V CMD lze základ vytvořit takto:

mkdir appmkdir app\apimkdir app\orchestratormkdir app\workersmkdir app\searchmkdir app\crawlermkdir app\parsermkdir app\statisticsmkdir app\aimkdir app\auditmkdir app\reportsmkdir databasemkdir datamkdir data\rawmkdir data\processedmkdir data\cachemkdir data\exportsmkdir configmkdir promptsmkdir prompts\researchermkdir prompts\statisticianmkdir prompts\analystmkdir prompts\auditormkdir prompts\synthesismkdir reportsmkdir logsmkdir testsmkdir scripts

type nul > app\__init__.pytype nul > app\api\__init__.pytype nul > app\orchestrator\__init__.pytype nul > app\workers\__init__.pytype nul > app\search\__init__.pytype nul > app\crawler\__init__.pytype nul > app\parser\__init__.pytype nul > app\statistics\__init__.pytype nul > app\ai\__init__.pytype nul > app\audit\__init__.pytype nul > app\reports\__init__.py

## 18. KROK 12 — konfigurace systému

Vytvoř soubor config\pipeline.yaml:

system:  name: Football Analysis Engine  version: "0.1.0"  timezone: Europe/Prague  environment: developmentserver:  host: 0.0.0.0  port: 8000database:  path: database/football.dbworkers:  notebook:    enabled: true  note9:    enabled: truepipeline:  max_retries: 3  request_timeout: 30  default_priority: 50logging:  level: INFO  directory: logsdata:  raw_directory: data/raw  processed_directory: data/processed  cache_directory: data/cache  export_directory: data/exports

## 19. KROK 13 — testovací FastAPI server

Vytvoř soubor app\api\server.py:

from datetime import datetime, timezonefrom fastapi import FastAPIapp = FastAPI(    title="Football Analysis Engine",    version="0.1.0",)@app.get("/")def root():    return {        "system": "Football Analysis Engine",        "status": "online",        "version": "0.1.0",    }@app.get("/api/health")def health():    return {        "status": "ok",        "timestamp": datetime.now(timezone.utc).isoformat(),    }@app.get("/api/worker/heartbeat")def worker_heartbeat():    return {        "status": "online",        "worker": "notebook",        "timestamp": datetime.now(timezone.utc).isoformat(),    }

## 20. KROK 14 — spuštění serveru

uvicorn app.api.server:app --host 0.0.0.0 --port 8000

Terminál musí zůstat spuštěný. Server musí hlásit běh na portu 8000.

## 21. KROK 15 — lokální test API

http://127.0.0.1:8000/

http://127.0.0.1:8000/api/health

http://127.0.0.1:8000/api/worker/heartbeat

http://127.0.0.1:8000/docs

Na /docs se musí zobrazit automatická dokumentace FastAPI a tři endpointy: /, /api/health a /api/worker/heartbeat.

## 22. KROK 16 — první SQLite databáze

Vytvoř scripts\init_database.py:

import sqlite3from pathlib import PathROOT = Path(__file__).resolve().parents[1]DB_PATH = ROOT / "database" / "football.db"def main():    DB_PATH.parent.mkdir(parents=True, exist_ok=True)    connection = sqlite3.connect(DB_PATH)    connection.execute("""        CREATE TABLE IF NOT EXISTS system_info (            id INTEGER PRIMARY KEY AUTOINCREMENT,            key TEXT NOT NULL UNIQUE,            value TEXT,            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP        )    """)    connection.execute("""        INSERT OR IGNORE INTO system_info (key, value)        VALUES ('system', 'Football Analysis Engine')    """)    connection.execute("""        INSERT OR IGNORE INTO system_info (key, value)        VALUES ('version', '0.1.0')    """)    connection.commit()    connection.close()    print(f"Database initialized: {DB_PATH}")if __name__ == "__main__":    main()

python scripts\init_database.py

Musí vzniknout soubor database\football.db.

## 23. KROK 17 — kontrola databáze

python -c "import sqlite3; c=sqlite3.connect('database/football.db'); print(c.execute("SELECT name FROM sqlite_master WHERE type=\'table\'").fetchall()); c.close()"

Správný výsledek obsahuje tabulku system_info.

## 24. KROK 18 — základní run_analysis.py

V kořeni vytvoř run_analysis.py:

from datetime import datetime, timezonedef main():    print("=" * 60)    print("FOOTBALL ANALYSIS ENGINE")    print("=" * 60)    print(f"Run started: {datetime.now(timezone.utc).isoformat()}")    print("System status: READY")    print("Pipeline status: NOT STARTED")    print("=" * 60)if __name__ == "__main__":    main()

python run_analysis.py

## 25. KROK 19 — první Git commit

git status

git add .

git commit -m "Initial Football Analysis Engine architecture"

git log --oneline

## 26. Finální kontrolní seznam ČÁSTI 1

Kontrola

Co ověřit

Výsledek

1

python --version

Funguje Python 3

2

git --version

Funguje Git

3

C:\FootballAnalysisEngine

Existuje projekt

4

(.venv)

Je aktivní virtuální prostředí

5

import fastapi... → OK

Základní balíčky fungují

6

database\football.db

Existuje SQLite databáze

7

python scripts\init_database.py

Inicializace projde

8

python run_analysis.py

Spouštěcí skript funguje

9

http://127.0.0.1:8000/

API odpoví

10

/api/health

Health odpoví

11

/api/worker/heartbeat

Heartbeat odpoví

12

/docs

Swagger dokumentace funguje

13

git log --oneline

Existuje první commit

## 27. Co systém po ČÁSTI 1 ještě neumí

vyhledávat fotbalové informace

stahovat zápasy

pracovat s aktuálními sestavami a absencemi

počítat formu a statistické modely

komunikovat s Note 9 workerem

používat SearXNG

spouštět predikční modely

provádět adversarial audit

vytvářet finální analytické reporty

To není chyba. ČÁST 1 pouze vytváří stabilní základ, na který se budou postupně napojovat další moduly.

## 28. Pravidla pro pokračování

Nepřeskakuj neúspěšný checkpoint.

Při chybě zachovej celou chybovou hlášku.

Nevytvářej ručně databázové tabulky, které mají vzniknout v dalších částech.

Nevystavuj FastAPI server veřejně na internet.

Neinstaluj další knihovny jen proto, aby „možná“ později byly potřeba.

První Git commit musí zůstat dostupný jako bezpečný návratový bod.

## 29. Co bude následovat v ČÁSTI 2

Po úspěšném checkpointu se začne budovat Samsung Galaxy Note 9 worker: Termux, Python, worker.py, heartbeat, registrace workeru, fronta úloh a bezpečná komunikace s notebookem. Teprve potom budeme přidávat vlastní SearXNG a první crawler.

Poznámka k návaznosti na hlavní dokumentaci: Tato část je instalační konkretizací doporučeného pořadí práce z Football Analysis Engine Dokumentace — nejprve Git projekt, FastAPI a základ, následně Note 9 worker, job queue, SearXNG, crawler a SQLite schéma.
