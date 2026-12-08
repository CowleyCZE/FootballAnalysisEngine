# CLI Live Run Verification Report (2026-12-10)

- **Repo / HEAD:** `2808a97` (`Make duckduckgo a default enabled engine per user decision A1 (TODO kvalita dotazu)`)
- **DB:** `database/football.db` (read-only `mode=ro`)

---

## ÚKOL 1 — Zpracování fronty

1. **Aktivní enginy SearXNG (`http://127.0.0.1:8080/config`):**
   - `enabled_engines`: `['wikipedia', 'bing', 'duckduckgo']` (odpovídá očekávání).
2. **Kontrola fronty (`SELECT id, job_type, status FROM jobs WHERE status='PENDING';`):**
   - Vrátila `0` záznamů (fronta je prázdná, nový běh zatím nebyl zadán).
   - Worker `run_worker.py` nebyl spuštěn.

---

## ÚKOL 2 — Vyhodnocení posledního běhu (read-only)

Nejnovější běh v DB zůstává `id=116` (`run_id='20261208_180236_M745_1285'`, `status='UNRESOLVED'`).

- **RESEARCH joby (`jobs`):** `SUCCESS = 15`, `FAILED = 2` (celkem `17`).
- **`reason_code` z `result_json`:**
  - `FILTERED_OUT`: `14`
  - `EMPTY_SEARCH`: `2`
  - `INSUFFICIENT_EVIDENCE`: `1`
- **`claims` a `claim_evidence` (`run_id=116`):** `claims = 0`, `claim_evidence = 0`.
- **`research_queries` (`FALLBACK` a `DISCOVERY_CS` přes `research_sessions.run_id=116`):**
  - `DISCOVERY_CS`: `result_count = 0` (`22×`)
  - `FALLBACK`: `result_count = 0` (`68×`)

*(Srovnání s během 116 nelze provést, protože nový běh zatím nebyl v DB vytvořen.)*

---

## ZÁVĚR — Zpráva PRO HLAVNÍ CHAT AI

1. **Počet RESEARCH úloh s `claims > 0`:** `0` (fronta `PENDING` byla prázdná, poslední běh v DB je stále `116`).
2. **Celkový počet `claims` a top 5 domén:** `0` claims (žádné zdrojové domény).
3. **Co selhává (`reason_code` v běhu 116):** `FILTERED_OUT` (`14×`), `EMPTY_SEARCH` (`2×`), `INSUFFICIENT_EVIDENCE` (`1×`) — vše z předchozího běhu před přepnutím SearXNG na `wikipedia + bing + duckduckgo`.
4. **Doporučení:** SearXNG je připravený (`['wikipedia', 'bing', 'duckduckgo']`). Je potřeba zadat nový běh (vytvořit `PENDING` joby v DB), aby bylo možné živě ověřit `claims > 0`.
