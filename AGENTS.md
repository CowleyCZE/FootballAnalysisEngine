# AGENTS.md – FootballAnalysisEngine

Pokyny pro AI agenty (Muse/Gitta i ostatní). Detailní pravidla session:
`AI-INSTRUKCE.md` a `PROJECT_INSTRUCTION.md`; backlog `opravy-todo.md`.
Pozor: `AI-INSTRUKCE.md` historicky říká pracovat přímo na `main` bez PR;
auditní implementace (od 26. 12. 2026) jde přes větev + PR – při konfliktu
se řiď pokynem uživatele v dané session a konflikt nahlas.

## Co to je

Evidence-first systém fotbalového researchu a predikcí (1-X-2, přesné
skóre): MasterOrchestrator + SQLite job queue, ResearchWorker (lokální
SearXNG), StatisticsWorker (Poisson/Dixon-Coles, xG české ligy), AIWorker
(Ollama/Groq), AdversarialAuditor. Python 3.12, FastAPI, Pydantic, pytest.
Žádná placená API.

## Pipeline – příkazy v pořadí

```bash
# 1. Databáze a historie
python3 scripts/init_database.py
python3 scripts/import_czech_league_dataset.py   # nebo scripts/import_history_csv.py
python3 scripts/stahni_xg.py                     # xG data (viz scripts/xg_zdroje.py)
python -m app.statistics.xg_import soubor.csv --source "nazev-zdroje" --dry-run

# 2. Backtest a kalibrace (bez zápisu configu; report je JSON)
python3 scripts/backtest.py --json /tmp/fae-backtest.json
python -m app.statistics.backtest --db database/football.db \
    --competition "Chance Liga" --report /tmp/fae-backtest.json
# --write-config / --fit-calibration jen na výslovný pokyn (mění modelovou konfiguraci)

# 3. Služby a preflight
python3 scripts/configure_searxng.py <runtime-config-dir>   # pak docker compose restart core v services/searxng/
ollama pull qwen2.5:3b
python3 scripts/preflight.py                 # DB, SearXNG, Ollama

# 4. Běh analýzy
python3 scripts/run_worker.py --worker-id worker-1
python3 menu.py                              # volba 4 = start, 6 = výsledky
# nebo API: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# POST /api/analysis/start, GET /api/analysis/{run_id}/result, GET /health
```

## Testy

```bash
python -m pytest tests/test_backtest.py tests/test_dataset_version.py  # konkrétní cesty
```

Celý `pytest` bez cesty ani `pytest -q` nespouštěj (vyhrazeno uživateli,
viz `AI-INSTRUKCE.md`). Crawler testy vyžadují `tqdm`.

## Pravidla pro modely a data

- **Cutoff**: predikce/backtest smí použít jen data před výkopem
  (`data_cutoff_at`); žádný únik budoucnosti do vstupů ani ladění.
  Validační část rozhoduje o zápisu configu, testovací část se k výběru
  nepoužívá.
- **Verze datasetu**: každý běh backtestu nese `dataset.version`
  (`xg-dataset-v1:<otisk>`, `app/statistics/dataset_version.py`) a
  `model_version`. Výsledky porovnávej jen při stejné verzi datasetu,
  nebo rozdíl výslovně uveď. Zdroj xG patří do `xg_metric_definition`.
- **Evidence-first**: AI je jen syntetizátor nad ověřenými claims; bez
  claims vrací `insufficient_data`, nevymýšlí fakta.
- Databáze `database/football.db` a config modelu
  (`config/model_params.yaml`) se mění jen záměrně, ne jako vedlejší
  efekt testů či backtestu bez `--write-config`.
