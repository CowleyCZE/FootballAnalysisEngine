# Produkční model v8 vs. experimentální Dixon-Coles MLE ratingy

Stav k 26. 12. 2026 (audit FOO-02). Shrnutí vychází z README,
`docs/form_signal_ablation.md` (§8–§10) a commitů `d795b3e`, `7e64b12`,
`f0a6f9b`, `1777294`. Nic nad rámec těchto zdrojů se zde netvrdí.

## Produkce: `poisson-dc-context-v8`

- Přesné skóre predikuje model verze `poisson-dc-context-v8`
  (s příponou `+tuned`, když se použijí parametry z `config/model_params.yaml`).
- Kombinuje nedávnou formu a góly/xG s exponenciálním vážením podle stáří
  (`FORM_DECAY` v `_team_rates`), venue split se shrinkage k celku,
  normalizaci na sílu soupeře heuristickými ratingy (výchozí rating engine
  `"heuristic"`), nízce váženou H2H historii a omezené kontextové korekce
  (únava, absence, rivalita, styl). Výstupem je normalizovaná mřížka 0–7 gólů.
- V8 vznikla 15. 12. 2026 odstraněním EWMA form multiplikátoru (commit
  `d795b3e`, rozhodnutí uživatele A). EWMA forma se dál jen reportuje
  v `factors.ewma_form`, do predikce nevstupuje.
- Důvod: produkční ablace na 654 zápasech Chance Ligy
  (`docs/backtest_ablation_production.json`, test n=197) ukázala přínos EWMA
  ≈ 0 (párové ΔBrier model − EWMA −0,00009, 95% CI [−0,0033, +0,0031]) a
  duplikaci recency vážení, které už dělá `FORM_DECAY`. Odstranění je
  zjednodušení bez měřitelné ztráty, ne prokázané zlepšení.

## Experiment: Dixon-Coles MLE ratingy (`dc_mle`)

- `compute_dc_mle_ratings` v `app/statistics/team_rating.py` (commit
  `7e64b12`, 16. 12. 2026) odhaduje útočné/obrané ratingy časově váženou
  maximum likelihood (Poisson, log-link, exponenciální úbytek
  `xi = 0.0030/den`, poloviční váha po ~231 dnech), čistý Python bez
  numpy/scipy, stejná shrinkage a limity jako heuristika, bez samostatného
  členu domácí výhody (tu řeší venue split downstream). Cutoff-safe.
- **Ve výchozím stavu vypnuté.** Produkce dál používá heuristické ratingy.
  Zapíná se per běh rating enginem `dc_mle`, resp. ablačními variantami
  `dc_mle` a `core_dc_mle` v `python -m app.statistics.backtest --ablation`.
- Rozdíl proti produkci je tedy jen v odhadu síly soupeřů (časově vážené MLE
  místo nečasově vážené heuristiky); zbytek modelu v8 se nemění. Dixon-Coles
  ρ korekce nízkých skóre je součástí jádra obou variant, experiment se jí
  netýká.

## Výsledek ablace DC MLE

Produkční ablace (654 zápasů, tuned params, report
`docs/backtest_ablation_dc_mle.json`, commit `f0a6f9b`; dev 366 / valid 91 /
test 197):

| Varianta | Brier valid | Brier test | ΔBrier test vs. reference | CI95 |
|---|---|---|---|---|
| reference (heuristic, v8) | 0,60335 | 0,58926 | — | — |
| `dc_mle` | 0,59759 | 0,58995 | +0,00069 | [−0,0062, +0,00758] |
| `core_dc_mle` | 0,58824 | 0,59951 | +0,01025 | [−0,00519, +0,02569] |

Závěr z 17. 12. 2026 (`docs/form_signal_ablation.md` §10, commit `1777294`):
měřitelný přínos ≈ 0, CI zahrnuje nulu, bodový odhad mírně horší;
`core_dc_mle` vyhrál validaci, ale na testu je horší (přeladění na validační
část). Nahrazení heuristiky MLE není prokázané, produkční výchozí zůstává
`"heuristic"`. `dc_mle` zůstává jako experiment pro budoucí přeladění
(např. ladění `xi` jen na validaci) nebo přehodnocení po dalších sezónách.

## Co není ověřeno / neví se

- Absence, únava a kontextové korekce nejsou ablačně ověřené (chybějí
  historické point-in-time snapshoty) — platí pro produkci i experiment.
- Kalibrace (`config/calibration_params.json`) v době ablace neexistovala,
  varianty běžely nekalibrovaně.
- Validační část dělení 56/14/30 je chronologicky stará (2021); při dalším
  rozhodování zvážit posun dělení.
- Zda se `dc_mle` s jiným `xi` chová lépe, není změřeno — neví se.
