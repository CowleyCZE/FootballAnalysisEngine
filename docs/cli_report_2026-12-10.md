# CLI Live Run Verification Report (2026-12-10)

- **Repo / HEAD:** `2808a97` (`Make duckduckgo a default enabled engine per user decision A1 (TODO kvalita dotazu)`)
- **DB:** `database/football.db` (read-only `mode=ro`)

---

## ÚKOL 1 — Zpracování fronty (18. kolo Chance Ligy, běhy `117`–`124`)

1. **Aktivní enginy SearXNG (`http://127.0.0.1:8080/config`):**
   - `enabled_engines`: `['wikipedia', 'bing', 'duckduckgo']`
2. **Spuštění běhů a workera:**
   - Přidáno 8 zápasů 18. kola Chance Ligy a spuštěny běhy `117`–`124`.
   - Worker `worker-cli-1` zpracoval celou frontu (všech 8 běhů dokončeno do stavu `UNRESOLVED`, `PENDING=0`, `CLAIMED=0`, `BLOCKED=0`).

---

## ÚKOL 2 — Vyhodnocení běhů `117`–`124` (read-only)

- **RESEARCH joby (`jobs`):** `SUCCESS = 118`, `FAILED = 13` (celkem `131`).
- **Počet RESEARCH úloh s `claims > 0`:** `15`
- **`reason_code` z `result_json`:**
  - `EMPTY_SEARCH`: `72`
  - `FILTERED_OUT`: `36`
  - `INSUFFICIENT_EVIDENCE`: `11`
  - *(bez `reason_code` / `NULL`)*: `10`
  - `LEGITIMATE_NOT_FOUND`: `2`
- **Celkový počet `claims` a `claim_evidence` (`run_id BETWEEN 117 AND 124`):**
  - `claims`: `511` (`117: 32`, `118: 29`, `120: 396`, `121: 54`; běhy `119, 122, 123, 124: 0`)
  - `claim_evidence`: `511`
- **Top 5 zdrojových domén (`claims` 117–124):**
  1. `www.sigma-global.com` (`132` claims)
  2. `en.wikipedia.org` (`113` claims)
  3. `www.sigmabenelux.com` (`96` claims)
  4. `fr.wikipedia.org` (`84` claims)
  5. `www.fotbalzpravy.cz` (`14` claims)

---

## ZÁVĚR — Zpráva PRO HLAVNÍ CHAT AI

1. **Počet RESEARCH úloh s `claims > 0`:** `15` (ze `131` RESEARCH jobů v bězích `117`–`124`).
2. **Celkový počet `claims` a top 5 domén:** `511` claims. Top 5 domén: `www.sigma-global.com` (`132`), `en.wikipedia.org` (`113`), `www.sigmabenelux.com` (`96`), `fr.wikipedia.org` (`84`), `www.fotbalzpravy.cz` (`14`).
3. **Co ještě selhává (`reason_code`):** `EMPTY_SEARCH` (`72×`), `FILTERED_OUT` (`36×`), `INSUFFICIENT_EVIDENCE` (`11×`), `LEGITIMATE_NOT_FOUND` (`2×`). Navíc u `Sigma Olomouc` prošly nerelevantní domény výrobce fotoaparátů (`sigma-global.com`, `sigmabenelux.com` — celkem 228 z 511 claims).
4. **Doporučení:**
   - Zpřesnit identitní/sportovní filtr pro klíčové slovo `Sigma` (vyřadit foto/optiku `sigma-global.com`, `sigmabenelux.com`).
   - Dořešit vysoký podíl `EMPTY_SEARCH` (`72×`) a `FILTERED_OUT` (`36×`) u ostatních zápasů (běhy `119, 122, 123, 124` měly `0` claims).
