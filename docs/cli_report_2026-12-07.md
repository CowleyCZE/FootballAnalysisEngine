# CLI Report — 2026-12-07 (TODO 4, 10, 19)

## Souhrn pro hlavní chat AI

Žádný z bodů (4, 10, 19) nebyl označen `[x]` v `opravy-todo.md`:
- **TODO 4** a **TODO 10** měly horší walk-forward holdout Brier než baseline (`0.59262`), proto byly dle pravidla přijetí revertovány (`git checkout -- app/statistics/score_predictor.py`).
- **TODO 19** byl částečně ověřen (SearXNG OK, Ollama OK, API `/health` OK, `test_calibration_artifact.py` 7/7 passed), ale živý research skončil bez `claims` / `ai_runs` (`claims=0`, `ai_runs=0`) a `--fit-calibration` nezapsal `config/calibration_params.json` (`fit 0 / validace 0`).

---

## TODO 4: Sjednocení vážení formy (`score_predictor.py`)
- **Baseline** (`docs/backtest_baseline_todo4_10.json`, 654 zápasů, 197 walk-forward):
  - Overall Brier: `0.6006` (1-X-2: `52.4 %`, skill `0.06379`)
  - **Holdout Brier: `0.59262`** (vs. rozšiřující baseline `0.68022`)
- **Po změně TODO 4** (`docs/backtest_todo4.json`, zúžení EWMA form multiplikátoru na `±4 %` a `xg_elo` na `±5 %`):
  - Overall Brier: `0.59983` (1-X-2: `52.3 %`, skill `0.06499`)
  - **Holdout Brier: `0.593`** (> `0.59262`)
- **Výsledek**: Změna revertována (`git checkout -- app/statistics/score_predictor.py`), bod **neoznačen** `[x]`.

## TODO 10: Časově vážený a doma/venku oddělený `opponent_ratings`
- **Po změně TODO 10** (`docs/backtest_after_todo4_10.json`, přidán `RATING_XI` do `TUNABLE_BOUNDS` a `ModelParams`, časový úbytek `exp(-xi * dny)` a doma/venku split s fallbackem při váze `< 3.0`):
  - Overall Brier: `0.6004` (1-X-2: `52.8 %`, skill `0.06411`)
  - **Holdout Brier: `0.59268`** (> `0.59262`)
- **Výsledek**: Změna revertována (`git checkout -- app/statistics/score_predictor.py`), bod **neoznačen** `[x]`.

## TODO 19: Živý research a kalibrační artefakt
- **Dostupnost služeb**: `SEARXNG-OK` (`127.0.0.1:8080`), `OLLAMA-OK` (`127.0.0.1:11434`), FastAPI `/health` `{"status":"ok"}` (`127.0.0.1:8000`).
- **Živé běhy** (s `data_cutoff_at = aktuální čas`, 8 zápasů 18. kola Chance Ligy, kontrolovány např. `20261207_214754_M746_4c29`, `20261207_214754_M745_e26c`, `20261207_214754_M747_d95c`):
  - Všechny doběhly do `CYCLE 3 / 3` se stavem `UNRESOLVED` (`66–71 SUCCESS`, `5–6 FAILED`).
  - `FAILED` úlohy byly obsahové/vyhledávací (`NO_RESULT` nebo prázdné raw výsledky ze SearXNG pro dotazy `team news injuries` / `fotbal tabulka Chance Liga`), nikoliv technický pád kódu.
  - End-to-end průchod: `audit_runs=3`, ale `claims=0` a `ai_runs=0`.
- **Kalibrace** (`docs/backtest_calibration_todo19.json`):
  - `Kalibrace: fit 0 / validace 0, config nezapsán` (málo out-of-sample predikcí). `config/calibration_params.json` nevznikl.
  - Unit testy `tests/statistics/test_calibration_artifact.py`: **7 passed**.
- **Výsledek**: Bod **neoznačen** `[x]`.
