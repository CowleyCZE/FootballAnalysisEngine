# SearXNG Availability Report — 2026-12-06

## 1. Preflight & Dostupnost nakonfigurovaných enginů
- `python scripts/preflight.py`: `searxng.ok = true` (`http://127.0.0.1:8080`).
- `SearXNGClient.engines_availability()`:
  - `available`: `true`
  - `n_engines`: `3`
  - `enabled_engines`: `["bing", "duckduckgo", "yahoo"]`

## 2. Živý testovací dotaz
- **Dotaz:** `"Slavia Praha fotbal"`
- **Počet vrácených výsledků:** `7`
- **Latence:** `863 ms` (`min_interval_seconds = 2.0`, `requests = 1`, `transient_retries = 0`)

## 3. Aktivní vs. nefunkční enginy (`availability_report()`)
- **Aktivní (bez chyby):** `bing`, `duckduckgo`
- **Chybující:** `yahoo` — `['yahoo', 'HTTP error']` (1× v `2026-12-06T15:36:10+00:00`)

## 4. Závěr
SearXNG je funkční a vrací relevantní výsledky s latencí pod 1 s. Limiter (`2.0 s`) ani seznam enginů nebylo nutné měnit.
