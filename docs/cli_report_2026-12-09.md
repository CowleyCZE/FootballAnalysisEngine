# CLI Verification Report (2026-12-09)

- **Repo / HEAD:** `5c07088` (`Add competition-based SearXNG query language and fix fallback filtered-count logging (TODO kvalita dotazu)`)
- **DB:** `database/football.db` (read-only `mode=ro`)

---

## ÚKOL 1 — Přímý test SearXNG s jazykem `cs-CZ` vs `all`

Testováno přes `curl -fsS "http://127.0.0.1:8080/search?q=<dotaz>&format=json&language=<lang>"`:

| Dotaz | `language=cs-CZ` (počet) | `language=all` (počet) | Prvních 5 titulů + domén |
| --- | ---: | ---: | --- |
| `Pardubice fotbal` | 0 | 0 | *(žádné výsledky)* |
| `Mladá Boleslav fotbal` | 0 | 0 | *(žádné výsledky)* |
| `Teplice fotbal` | 0 | 0 | *(žádné výsledky)* |

Poznámka: `unresponsive_engines` v odpovědi SearXNG bylo `[]` (žádný engine nebyl hlášen jako neodpovídající, ale instance vrátila 0 výsledků pro všechny dotazy v obou jazycích).

---

## ÚKOL 2 — Živý běh workeru s novým kódem

Kontrola fronty (`SELECT id, job_type, status FROM jobs WHERE status='PENDING';`) nevrátila žádné záznamy.
**Fronta byla prázdná, úkol 2 vynechán.**

---

## ÚKOL 3 — DB diagnostika posledního běhu (read-only)

Poslední 3 běhy (`SELECT id, run_id, status, started_at FROM runs ORDER BY id DESC LIMIT 3;`):
- `116 | 20261208_180236_M745_1285 | UNRESOLVED | 2026-12-08T18:02:36.013134+00:00`
- `115 | 20261208_174307_M745_0306 | UNRESOLVED | 2026-12-08T17:43:07.109451+00:00`
- `114 | 20261208_015500_M752_a642 | UNRESOLVED | 2026-12-08T01:55:00.114868+00:00`

### Nejnovější běh (`id=116`, `run_id='20261208_180236_M745_1285'`)
- **RESEARCH joby (`jobs`):** `SUCCESS = 15`, `FAILED = 2` (celkem 17).
- **Počet záznamů v `claims` (`WHERE run_id=116`):** `0`.
- **Rozdělení `result_count` pro `research_queries` s `query_type='FALLBACK'` (`JOIN research_sessions rs ON rq.session_id = rs.id WHERE rs.run_id = 116`):**
  - `result_count = 0`: `68` dotazů.

### Rozbor rozporu `claims=0` vs. `SUCCESS` RESEARCH joby
V tabulce `claims` pro `run_id=116` žádné záznamy nejsou (`0`). Nejde o chybu SQL filtru při výpisu, ale o to, že RESEARCH joby jsou označeny jako `SUCCESS` i v případě, kdy extrahují `0` claims.

Důkaz z `result_json` jednoho `SUCCESS` jobu (`jobs.id = 1935`):
```json
{
  "claims": [],
  "diagnostics": {
    "search": {
      "queries_planned": 12,
      "queries_failed": 0,
      "raw_results": 20,
      "unique_urls": 20,
      "sport_filtered": 19,
      "cutoff_filtered": 19,
      "identity_passed": 0,
      "queries_with_diagnostics": 7,
      "diagnostics_available": true,
      "identity_dropped_samples": [
        "Log In or Sign Up | LinkedIn <https://www.linkedin.com/>",
        "LinkedIn Login, Sign in | LinkedIn <https://www.linkedin.com/login/>",
        "LinkedIn | LinkedIn <https://in.linkedin.com/company/linkedin>"
      ]
    },
    "sources": {
      "selected": 0,
      "crawled": 0,
      "crawl_failed": 0,
      "documents_parsed": 0
    },
    "claims": {
      "extracted": 0,
      "valid": 0,
      "conflicts": 0
    }
  }
}
```

---

## ZÁVĚR — Zpráva PRO HLAVNÍ CHAT AI

1. **SearXNG `cs-CZ` vs `all`:** Nepomohlo — lokální instance SearXNG (`127.0.0.1:8080`) vrátila `0` výsledků pro všechny 3 dotazy jak s `language=cs-CZ`, tak s `language=all` (`unresponsive_engines: []`).
2. **Živý běh workeru a DB stav:** Fronta `PENDING` jobů byla prázdná, worker nebyl spuštěn. V posledním běhu (`id=116`, `20261208_180236_M745_1285`) bylo `15` `SUCCESS` a `2` `FAILED` RESEARCH jobů, `68` `FALLBACK` dotazů mělo `result_count=0`, `claims=0`.
3. **Kde se ztrácejí claims:** Neztrácejí se ve SQL filtru při výpisu — v DB pro `run_id=116` vůbec nevznikly (`claims` = 0). `SUCCESS` job (např. `id=1935`) má v `result_json` přímo `"claims": []` a `diagnostics.claims: {"extracted": 0, "valid": 0, "conflicts": 0}`, protože po identitním filtru prošlo `0` zdrojů (`identity_passed: 0`, `sources.selected: 0`).
4. **Co zbylo:** Ověřit konfiguraci/enginy lokálního SearXNG (proč vrací 0 výsledků i pro základní dotazy) a případně po zprovoznění SearXNG spustit nový běh s `PENDING` RESEARCH joby pro otestování `5c07088` v praxi.
