# Fallback Verification Report — 2026-12-08 (commit `9b9e5c3`)

## Závěr pro hlavní chat AI

1. **SearXNG `/config`**: ověřeno, aktivní jsou pouze `['bing', 'wikipedia']`.
2. **Srovnání `RESEARCH` úloh (`FAILED` před vs. po)**:
   - **Předchozí běh (`20261207_214754*`)**:
     - `20261207_214754_M745_e26c` (Match 745): `SUCCESS: 13`, `FAILED: 2`
     - `20261207_214756_M752_8981` (Match 752): `SUCCESS: 15`, `FAILED: 2`
   - **Nový běh (`20261207_231512*`)**:
     - `20261207_231512_M745_9e29` (Match 745): `SUCCESS: 14`, `FAILED: 2`
     - `20261207_231512_M752_a844` (Match 752): `SUCCESS: 15`, `FAILED: 2` (v době dotazu ještě 1 `CLAIMED`, 1 `PENDING`)
3. **`error_text` u `FAILED` `RESEARCH` úloh v novém běhu**:
   - `20261207_231512_M745_9e29`:
     - `Vyhledávač SearXNG nevrátil žádné raw výsledky pro dotaz 'Mladá Boleslav team news injuries'.; SearXNG nevrátil seznam použitých enginů...`
     - `Vyhledávač SearXNG nevrátil žádné raw výsledky pro dotaz 'Pardubice fotbal tabulka Chance Liga'.; SearXNG nevrátil seznam použitých enginů...`
   - `20261207_231512_M752_a844`:
     - `Vyhledávač SearXNG nevrátil žádné raw výsledky pro dotaz 'Teplice fotbal tabulka Chance Liga'.; SearXNG nevrátil seznam použitých enginů...`
     - `Job produced non-successful outcome status: NO_RESULT`
4. **Fallback dotazy (`query_type = 'FALLBACK'`)**:
   - V `research_queries` pro oba nové runy je **0** dotazů typu `FALLBACK`.
   - **Příčina / co zbývá**: běžící proces `worker-cli-1` byl spuštěn už `pro06` (před `git pull`), takže má v paměti starý kód bez commitu `9b9e5c3`. Pro reálné ověření fallbacku je potřeba restartovat `worker-cli-1` a spustit nový run.
