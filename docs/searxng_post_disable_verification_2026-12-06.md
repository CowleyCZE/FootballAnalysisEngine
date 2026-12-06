# Post-Disable SearXNG Verification Report — 2026-12-06 (TODO 25)

## 1. Stav enginů po restartu `searxng-core`

- `git pull --ff-only origin main` potvrdil commit `168f7bd` (`services/searxng/core-config/settings.yml` má `yahoo` i `duckduckgo` nastaveno na `disabled: true`).
- Kontejner `searxng-core` byl restartován (`docker restart searxng-core`).
- `python scripts/preflight.py`: `searxng.ok = true`.
- `SearXNGClient().engines_availability()`:
  - `available = true`
  - `n_engines = 3`
  - **`enabled_engines = ["bing", "duckduckgo", "yahoo"]`** (beze změny).
- **Příčina:** `docker inspect searxng-core` ukazuje, že kontejner má namountovaný adresář `services/searxng/runtime-config-1000-managed -> /etc/searxng`, nikoli `services/searxng/core-config/settings.yml`. Změna v `core-config/settings.yml` se proto do běžící instance nepropsala. (Konfigurace nebyla dle zadání měněna.)

## 2. Tabulka 5 testovacích dotazů (před vs. po restartu)

| Dotaz | Před (`Sada 1–3`, průměr latence / raw / final) | Po restartu (latence / raw / final) | Chyby enginů po restartu |
|---|---|---|---|
| `Slavia Praha fotbal` | 5184 ms / 5.0 / 0 | **9214.8 ms / 5 / 0** | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |
| `Sparta Praha Chance Liga tabulka` | 2707 ms / 10.0 / 10 | **210.3 ms / 10 / 10** | `duckduckgo (Suspended: timeout)`, `yahoo (Suspended: HTTP error)` |
| `Viktoria Plzen injury team news` | 7419 ms / 1.7 / 0 | **11027.8 ms / 0 / 0** | `duckduckgo (timeout)`, `yahoo (Suspended: HTTP error)` |
| `Banik Ostrava recent form results` | 9797 ms / 0.0 / 0 | **9181.3 ms / 0 / 0** | `duckduckgo (Suspended: timeout)`, `yahoo (Suspended: HTTP error)` |
| `Mladá Boleslav fotbal aktuální zprávy` | 3344 ms / 1.7 / 0 | **175.6 ms / 10 / 0** | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |

## 3. Závěr

- Chybovost `duckduckgo` i `yahoo` **neklesla na 0** (zůstává 100 % — 5/5 dotazů), protože `searxng-core` čte konfiguraci z `services/searxng/runtime-config-1000-managed/settings.yml` místo `services/searxng/core-config/settings.yml`.
- `final` výsledky: `Sparta Praha Chance Liga tabulka` vrátila `10/10`, zbývající 4 dotazy měly `final = 0`.
- **Další krok:** Synchronizovat `services/searxng/runtime-config-1000-managed/settings.yml` (nebo upravit mount v `docker-compose.yml` pro `searxng-core`) a znovu restartovat `searxng-core`.
