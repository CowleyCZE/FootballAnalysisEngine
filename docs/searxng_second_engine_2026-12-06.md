# Second SearXNG Engine Verification Report — 2026-12-06 (TODO 27)

## 1. Preflight a výchozí stav (PŘED)

- `python scripts/preflight.py`: `searxng.ok = true`.
- `SearXNGClient().engines_availability()` před změnou:
  - `available = true`, `n_engines = 3`, `enabled_engines = ["bing"]`.
- Baseline měření (`3 sady × 5 dotazů`, uloženo v [searxng_baseline_todo27_2026-12-06.json](file:///home/cowley/FootballAnalysisEngine/docs/searxng_baseline_todo27_2026-12-06.json)):
  - `0 %` chyb enginů (`errors = []`), latence `148.6–2109.1 ms`.
  - `Sparta Praha Chance Liga tabulka` vracela `raw=10, final=10` ve všech 3 sadách; `Slavia Praha fotbal` `raw=10` (1/3 sad), `Banik Ostrava` `raw=10` (1/3 sad), `Mladá Boleslav` `raw=6` (1/3 sad).

## 2. Diagnostika `mojeek` (Krok 3)

- V `services/searxng/runtime-config-1000-managed/settings.yml` byl `mojeek` uveden jak v `keep_only`, tak v `engines` (`disabled: false`).
- `GET http://127.0.0.1:8080/config` z běžící instance (`docker.io/searxng/searxng:latest`) vrátil pouze `3` enginy: `['bing', 'duckduckgo', 'yahoo']` — **`mojeek` v `/config` zcela chybí** (`[]`), takže jej SearXNG při startu zahodil.

## 3. Živé testy kandidátních enginů (Krok 4)

| Kandidát | Aktivní v `/config`? | Chybovost (15 dotazů) | Latence (ms) | Verdikt |
|---|---|---|---|---|
| `mojeek` | Ne (chybí v `/config`) | — | — | **Vyřazen** (odstraněn z `SEARCH_ENGINES`) |
| `startpage` | Ne (chybí v `/config`) | — | — | **Vyřazen** |
| **`wikipedia`** | **Ano** (`['bing', 'wikipedia']`) | **0/15 (0 %)** | **150.3–2344.7 ms** | **Přijat** (přidán do `SEARCH_ENGINES`) |

## 4. Finální stav (PO)

- `scripts/configure_searxng.py` upraven: `SEARCH_ENGINES = ("yahoo", "duckduckgo", "bing", "wikipedia")`, `DISABLED_ENGINES = ("yahoo", "duckduckgo")`.
- Obě runtime konfigurace (`runtime-config-1000/settings.yml` i `runtime-config-1000-managed/settings.yml`) regenerovány a `searxng-core` znovu vytvořen.
- `SearXNGClient().engines_availability()`: **`enabled_engines = ["bing", "wikipedia"]`** (`n_engines = 4`, `available = true`).
- Finální měření (`3 sady × 5 dotazů`): **`0/15` chyb (0 %)**, `Sparta Praha Chance Liga tabulka` `raw=10, final=10` ve všech 3 sadách, `Mladá Boleslav fotbal aktuální zprávy` `raw=10` (sada 3).

## 5. Závěr

Cíl bodu 27 splněn: SearXNG má **2 funkční enginy (`bing`, `wikipedia`)** s **0 % chybovostí** a bez závislosti na jediném enginu.
