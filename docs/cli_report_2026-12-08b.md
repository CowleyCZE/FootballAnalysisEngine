# Fallback Verification Report Part 2 — 2026-12-08 (commit `f8e5867`)

## Závěr pro hlavní chat AI

1. **SearXNG `/config`**: ověřeno, aktivní jsou pouze `['bing', 'wikipedia']`. Worker `worker-cli-1` byl restartován před spuštěním nových runů (`20261208_015459_M745_5476` a `20261208_015500_M752_a642`).
2. **a) `research_queries` s `query_type = 'FALLBACK'`**:
   - `20261208_015459_M745_5476`: **0**
   - `20261208_015500_M752_a642`: **0**
3. **b) `RESEARCH` úlohy dle stavu** (v době kontroly ještě dobíhalo posledních 6 `PENDING` úloh):
   - `20261208_015459_M745_5476`: `SUCCESS: 5`, `FAILED: 2`, `PENDING: 6`
   - `20261208_015500_M752_a642`: `SUCCESS: 4`, `FAILED: 2`, `CLAIMED: 1`, `PENDING: 6`
   - **Přesný `error_text` všech `FAILED` `RESEARCH` úloh**:
     - `20261208_015459_M745_5476` (1): `10 výsledků prošlo s neověřeným datem publikace a sníženou důvěrou.; Identitní/relevanční filtr vyřadil 10 výsledků (nedostatečná shoda týmu/soutěže).; ... Vyhledávač SearXNG nevrátil žádné raw výsledky pro dotaz 'Mladá Boleslav injury team news 2026-12-12' / 'Mladá Boleslav team news injuries' / 'Mladá Boleslav zranění suspendace sestava'.`
     - `20261208_015459_M745_5476` (2): `Vyhledávač SearXNG nevrátil žádné raw výsledky pro dotaz 'Pardubice team news injuries' / 'Pardubice zranění suspendace sestava' / 'Pardubice recent form results' / 'Pardubice league table statistics'.; SearXNG nehlásil žádný neodpovídající engine – odpověď byla zřejmě legitimně prázdná (dotaz nic nenašel), nikoli chyba instance.`
     - `20261208_015500_M752_a642` (1): `10 výsledků prošlo s neověřeným datem publikace a sníženou důvěrou.; Identitní/relevanční filtr vyřadil 10 výsledků (nedostatečná shoda týmu/soutěže).; ... Vyhledávač SearXNG nevrátil žádné raw výsledky pro dotaz 'Teplice injury team news 2026-12-14' / 'Teplice team news injuries' / 'Teplice zranění suspendace sestava'.`
     - `20261208_015500_M752_a642` (2): `Job produced non-successful outcome status: NO_RESULT`
4. **c) Počet `claims` na run**:
   - `20261208_015459_M745_5476`: **0**
   - `20261208_015500_M752_a642`: **0**
5. **d) Rozpad `claims` podle domény / `claim_type`**:
   - Prázdný (`[]`), protože oba runy vyprodukovaly `0` claims.
