# Repeated SearXNG Availability Measurements — 2026-12-06 (TODO 25)

## 1. Preflight
- `python scripts/preflight.py`: `searxng.ok = true` (lokální SearXNG dostupný).
- Konfigurace (`services/searxng/core-config/settings.yml`, `app/search/searxng_client.py`) **nebyla měněna**.

## 2. Sady měření (3 sady × 5 dotazů)

### Sada 1 (`2026-12-06T17:19:16Z`)
| Dotaz | Latence (ms) | Raw | Final | Chyby enginů |
|---|---:|---:|---:|---|
| `Slavia Praha fotbal` | 326.4 | 9 | 0 | `duckduckgo (CAPTCHA)`, `yahoo (HTTP error)` |
| `Sparta Praha Chance Liga tabulka` | 7733.7 | 10 | 10 | `duckduckgo (timeout)`, `yahoo (Suspended: HTTP error)` |
| `Viktoria Plzen injury team news` | 9229.8 | 0 | 0 | `duckduckgo (timeout)`, `yahoo (HTTP error)` |
| `Banik Ostrava recent form results` | 9181.7 | 0 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (Suspended: HTTP error)` |
| `Mladá Boleslav fotbal aktuální zprávy` | 3329.2 | 0 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |

### Sada 2 (`2026-12-06T17:19:51Z`)
| Dotaz | Latence (ms) | Raw | Final | Chyby enginů |
|---|---:|---:|---:|---|
| `Slavia Praha fotbal` | 6037.7 | 6 | 0 | `duckduckgo (timeout)`, `yahoo (HTTP error)` |
| `Sparta Praha Chance Liga tabulka` | 205.4 | 10 | 10 | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |
| `Viktoria Plzen injury team news` | 1992.2 | 5 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (Suspended: HTTP error)` |
| `Banik Ostrava recent form results` | 11005.1 | 0 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (Suspended: HTTP error)` |
| `Mladá Boleslav fotbal aktuální zprávy` | 3368.4 | 5 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |

### Sada 3 (`2026-12-06T17:20:19Z`)
| Dotaz | Latence (ms) | Raw | Final | Chyby enginů |
|---|---:|---:|---:|---|
| `Slavia Praha fotbal` | 9188.8 | 0 | 0 | `duckduckgo (timeout)`, `yahoo (HTTP error)` |
| `Sparta Praha Chance Liga tabulka` | 183.2 | 10 | 10 | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |
| `Viktoria Plzen injury team news` | 11035.9 | 0 | 0 | `duckduckgo (timeout)`, `yahoo (Suspended: HTTP error)` |
| `Banik Ostrava recent form results` | 9203.6 | 0 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (Suspended: HTTP error)` |
| `Mladá Boleslav fotbal aktuální zprávy` | 3333.7 | 0 | 0 | `duckduckgo (Suspended: timeout)`, `yahoo (HTTP error)` |

## 3. Souhrnná tabulka per engine (15 dotazů)

| Engine | Dotazů | Selhání | Chybovost | Typy chyb |
|---|---:|---:|---:|---|
| `duckduckgo` | 15 | 15 | **100 %** | `CAPTCHA` (1×), `timeout` (5×), `Suspended: timeout` (9×) |
| `yahoo` | 15 | 15 | **100 %** | `HTTP error` (7×), `Suspended: HTTP error` (8×) |

## 4. Srovnání s předchozím měřením a závěr

- V předchozích měřeních z 6. 12. 2026 (`docs/query_targeting_live_2026-12-06.md`) selhávaly `duckduckgo` (`CAPTCHA` / `Suspended: access denied`) a `yahoo` (`HTTP error` / `Suspended: HTTP error`) na všech dotazech.
- **Závěr:** Chyby `duckduckgo` i `yahoo` jsou **opakované a trvalé** (100 % selhání napříč všemi 3 sadami / 15 dotazy), nikoli jednorázové. Konfigurace enginů nebyla měněna; případná úprava mixu enginů je na rozhodnutí hlavního chatu AI / vlastníka.
