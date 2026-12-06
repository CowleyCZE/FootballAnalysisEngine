# Final SearXNG Engine Verification Report — 2026-12-06 (TODO 25)

## 1. Enabled enginy po restartu (`searxng-core`)

- Potvrzen commit `a6298c0`, regenerován `services/searxng/runtime-config-1000-managed/settings.yml` a kontejner `searxng-core` znovu vytvořen (`SEARXNG_CONFIG_DIR=./runtime-config-1000-managed docker compose up -d --force-recreate core`).
- `python scripts/preflight.py`: `searxng.ok = true`.
- `SearXNGClient().engines_availability()`:
  - `available = true`
  - `n_engines = 3`
  - **`enabled_engines = ["bing"]`** (`mojeek` není v této instanci aktivní; `duckduckgo` a `yahoo` jsou úspěšně vypnuté).

## 2. Tabulka 5 testovacích dotazů (před vs. po)

| Dotaz | Před (latence / raw / final / chyby) | Po (latence / raw / final / chyby) |
|---|---|---|
| `Slavia Praha fotbal` | `9214.8 ms` / 5 / 0 / `duckduckgo, yahoo` | **`137.7 ms`** / 0 / 0 / **žádné (`[]`)** |
| `Sparta Praha Chance Liga tabulka` | `210.3 ms` / 10 / 10 / `duckduckgo, yahoo` | **`2118.6 ms`** / 10 / 10 / **žádné (`[]`)** |
| `Viktoria Plzen injury team news` | `11027.8 ms` / 0 / 0 / `duckduckgo, yahoo` | **`1885.0 ms`** / 0 / 0 / **žádné (`[]`)** |
| `Banik Ostrava recent form results` | `9181.3 ms` / 0 / 0 / `duckduckgo, yahoo` | **`2002.3 ms`** / 0 / 0 / **žádné (`[]`)** |
| `Mladá Boleslav fotbal aktuální zprávy` | `175.6 ms` / 10 / 0 / `duckduckgo, yahoo` | **`2020.9 ms`** / 0 / 0 / **žádné (`[]`)** |

## 3. Závěr

- **Chybovost enginů klesla na `0 %`** (`0` chyb `duckduckgo`/`yahoo`, `unresponsive = []`, `errors = []` u všech 5 dotazů).
- Latence u dotazů, které dříve čekaly na 9–11s timeouty `duckduckgo`, klesla na **0.14–2.02 s**.
- Jediným aktivním enginem je `bing` (`Sparta Praha Chance Liga tabulka` vrátila `10/10` výsledků, ostatní 4 dotazy `0` raw výsledků).
