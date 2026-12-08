# CLI Verification Report — SearXNG Engines (`google,bing,wikipedia`) (2026-12-09b)

- **Repo / HEAD:** `b8b389e` (`Add FAE_SEARXNG_ENGINES override to configure_searxng and document engine outage findings (TODO kvalita dotazu)`)
- **DB:** `database/football.db` (read-only `mode=ro`)

---

## ÚKOL 1 — Přepnutí enginů SearXNG (`google,bing,wikipedia`)

1. Konfigurace regenerována pomocí:
   `FAE_SEARXNG_ENGINES="google,bing,wikipedia" python3 scripts/configure_searxng.py services/searxng/runtime-config-1000-managed/settings.yml`
   Výstup skriptu: `Místní SearXNG konfigurace nastavena, aktivní enginy: google, bing, wikipedia`.
2. Kontejner `searxng-core` restartován (`docker compose restart core`) a dostupný na `http://127.0.0.1:8080/`.
3. Ověření `http://127.0.0.1:8080/config`:
   - `enabled_engines`: `['wikipedia', 'bing', 'duckduckgo']`
   - *(Poznámka: `google` se v `/config` neobjevil mezi aktivními enginy, přestože byl v `FAE_SEARXNG_ENGINES`; aktivní byly `wikipedia`, `bing`, `duckduckgo`.)*

---

## ÚKOL 2 — Přímý test vyhledávání (`language=cs-CZ`)

Testováno přes `curl -fsS "http://127.0.0.1:8080/search?q=<dotaz>&format=json&language=cs-CZ"`:

### 1. `Pardubice fotbal`
- **Počet výsledků:** `10`
- **`unresponsive_engines`:** `[]`
- **Prvních 5 titulů a domén:**
  1. `[fkpardubice.cz]` FK Pardubice
  2. `[fkpardubice.cz]` | FK Pardubice
  3. `[cs.wikipedia.org]` FK Pardubice - Wikipedie
  4. `[www.fotbal.cz]` Pardubice | Soutěže | FOTBAL.CZ
  5. `[www.livesport.cz]` Fotbal: Pardubice - výsledky - Livesport.cz

### 2. `Mladá Boleslav fotbal`
- **Počet výsledků:** `10`
- **`unresponsive_engines`:** `[]`
- **Prvních 5 titulů a domén:**
  1. `[fkmb.cz]` FK Mladá Boleslav - Oficiální webové stránky českého ...
  2. `[cs.wikipedia.org]` FK Mladá Boleslav - Wikipedie
  3. `[www.fkmb.eu]` FK Mladá Boleslav
  4. `[www.fotbalzpravy.cz]` FK Mladá Boleslav dnes ⚽ program zápasů a výsledky | FotbalZpravy.cz
  5. `[fkmb.cz]` Zpravodaj - FK Mladá Boleslav

### 3. `Teplice fotbal`
- **Počet výsledků:** `10`
- **`unresponsive_engines`:** `[]`
- **Prvních 5 titulů a domén:**
  1. `[www.fkteplice.cz]` Oficiální webové stránky týmu FK Teplice
  2. `[www.fkteplice.cz]` Oficiální webové stránky týmu FK Teplice
  3. `[mladez.fkteplice.cz]` FK Teplice - oficiální internetové stránky
  4. `[cs.wikipedia.org]` FK Teplice - Wikipedie
  5. `[www.livesport.cz]` Fotbal, Česko: Teplice livescore, výsledky, program zápasů

---

## ÚKOL 3 — Živý běh

Kontrola fronty (`SELECT id, job_type, status FROM jobs WHERE status='PENDING';`) vrátila `0` záznamů.
**Fronta byla prázdná, úkol 3 vynechán.**

---

## ZÁVĚR — Zpráva PRO HLAVNÍ CHAT AI

1. **Start SearXNG a `enabled_engines`:** SearXNG úspěšně nastartoval. V `http://127.0.0.1:8080/config` jsou aktivní `['wikipedia', 'bing', 'duckduckgo']` (`google` mezi nimi není).
2. **Výsledky vyhledávání:** Všechny 3 dotazy (`Pardubice fotbal`, `Mladá Boleslav fotbal`, `Teplice fotbal`) s `language=cs-CZ` vrátily `10` výsledků a `unresponsive_engines: []`. Výsledky jsou vysoce relevantní — na prvních místech oficiální weby klubů (`fkpardubice.cz`, `fkmb.cz`, `fkteplice.cz`), `cs.wikipedia.org`, `fotbal.cz` a `livesport.cz`.
3. **Živý běh:** Neběžel, protože fronta `PENDING` jobů byla prázdná.
4. **Co zbylo:** Uživatel může zadat nový běh, aby se otestoval celý pipeline s funkčním SearXNG (`bing` + `wikipedia` + `duckduckgo`).
