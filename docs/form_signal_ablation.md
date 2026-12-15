# Ablace signálů nedávné formy (Chance Liga) — oprava EWMA + mapování + backtest

Datum: 13. 12. 2026 · Revize kódu: `388bd6b` (oprava EWMA) + `a02a9ed` (ablační přepínače), základ `1ae4a2d` (před opravou)
Prostředí: sandbox clone (bez přístupu k produkčnímu stroji i produkční DB)

## 1. Zdroj dat a omezení

- **Produkční DB `database/football.db` není v sandboxu dostupná** (soubor prázdný, 0 B). Backtest byl proto
  proveden na **lokální dočasné DB** sestavené výhradně z verzovaných CSV snapshotů
  (`database/data_csv/chance_liga_dataset.csv`, import `scripts/import_history_csv.py`): 91 odehránaných zápasů
  Chance Ligy 2026-27 (25. 7. – 24. 10. 2026), všechny s xG, bez npxG a game-state xG (ty v CSV nejsou).
- Po filtrování na min. 5 předchozích zápasů obou týmů zbývá **48 vyhodnotitelných zápasů**:
  vývoj 26 (28. 8. – 19. 9.), validace 7 (19. 9. – 9. 10.), test 15 (10. – 23. 10.).
- **Důsledek: vzorek je pro závěrečné rozhodnutí příliš malý.** Všechny čísla níže jsou orientační;
  nic z nich není dostatečný důkaz pro změnu produkčního modelu. Přesný pokyn pro produkční běh je v §6.

## 2. Příčina selhání testu `test_ewma_weights_recent_matches_higher`

- Příkaz: `python -m pytest tests/statistics/test_form_ewma.py -p no:seleniumbase -q`
- Výsledek před opravou: 1 failed, 3 passed — `assert form["gd_ewma"] > 0` dostalo `-0.1668`.
- **Příčina (implementační bug, ne chyba testu):** klasická EWMA rekurze `r = α·x + (1−α)·r` zasetá
  první hodnotou dává **nejstaršímu** zápasu váhu `(1−α)^(n−1)`. Pro `n = 4` a `alpha = 0.28` je to 0.373,
  tedy **víc než váha nejnovějšího zápasu (α = 0.28)**. Váhy tedy nebyly monotonní v čase — kód sice
  dokumentuje „nedávné zápasy mají vyšší váhu“, ale pro krátkou historii (do ~5 zápasů, což je běžná
  sezónní situace) platil opak a staré prohry ovládly výsledek. TODO bod ř. 18 to umožňoval opravit
  na implementační úrovni.
- **Oprava (nejmenší smysluplná, `app/statistics/form.py` `_ewma`):** normalizovaná finitní okenní EWMA —
  váhy `α(1−α)^(n−i) / (1−(1−α)^n)` jsou **přísně rostoucí s aktuálností pro každé n**, pro `n = 1` identita.
  Pro dlouhou historii konverguje k původnímu chování. `DEFAULT_EWMA_ALPHA` ani produkční config se neměnily.
- Regresní testy přidány (`tests/statistics/test_form_ewma.py`, celkem 9): obrácené časové pořadí stejných
  výsledků (nedávná forma musí vyhrát), prázdná historie, jeden zápas (identita), shodné výkony (váhy
  sumují na 1), přidání starých proher nesmí převalit nejnovější výhru.
- Plná regrese po opravě: **1098 passed / 1 skipped / 0 failed** (`python3 -m pytest tests --ignore=tests/crawler -p no:seleniumbase -q`).
  Doposud známý fail tedy zmizel, žádný nový nevznikl.

## 3. Mapování: kde model používá nedávnou formu

Všchny tři cesty čerpají ze stejného zdroje — posledních ~10–20 zápasů týmu (góly + xG z `match_statistics`,
řazeno podle `scheduled_at`, jen zápasy před `data_cutoff_at`):

| Signál | Vstupy | Místo úsoku | Efekt |
|---|---|---|---|
| `FORM_DECAY` v `_team_rates` (`_weighted_mean`) | góly a xG/xGA z posledních 20 zápasů (blend `XG_WEIGHT=0.35`), již **normalizované na sílu soupeře** (`ratings`) | váhy `exp(−0.14·pořadí)` u attack/defence týmu (i u H2H) | převažují nedávné výkony v odhadu attack/defence |
| EWMA forma (`FormEngine.calculate_ewma_form`) | gd/xgd/bodý ze stejných zápasů, **také normalizované na sílu soupeře** (stejné `ratings`), venue split | multiplikátor ±8 % na attack/defence obou týmů (`form_score` → `1 + 0.03·score`) | znovu převažujé **téžé** nedávné výkony |
| `xg_elo` multiplikátor (`calculate_team_features`) | chronologická řada všech xG pozorování soutěže; Elo update `Δ = 24·(sigmoid(xGD/0.75) − očekáváno)` | multiplikátor ±10 % (cap) na attack/defence | **složený signál**: aktualizace Elo čerpá z nedávného xGD (forma), ale očekávaná hodnota závisí na ratingu soupeře — síla soupeře a forma jsou zde **neoddělitelné**; efekt nelze přisuzovat jen formě |

Překryv: FORM_DECAY i EWMA zpracovávají **stejné nedávné výkony, oba je normalizují na sílu soupeře**
(dvakrát stejnou korekcí) a oba výsledky se navzájem násobí do attack/defence. To je reálné dvojité
započtení recency signálu (bod ř. 15), jeho velikost je ale omezená (±8 % cap u EWMA). Společný vstup
sám o sobě chybou není — chyba by byla, pokud by se stejná informace sčítala s nesouměrnými váhami.

### Konkrétní zápas: Slavia Praha – Mladá Boleslav (match_id 4, 23. 10. 2026 22:00 UTC)

Očekávané góly po přidání jednotlivých korekcí (kumulativně, vše point-in-time před výkopem):

| Stupeň | xG domácí | xG hosté | P(H/D/A) |
|---|---|---|---|
| A) statistické jádro (bez recency, bez EWMA, bez xg_elo) | 3.0710 | 0.7650 | 0.825 / 0.113 / 0.062 |
| B) + FORM_DECAY (recency v `_team_rates`) | 2.8200 | 0.6720 | 0.814 / 0.123 / 0.063 |
| C) + EWMA forma (form_score domácí +1.33, hosté −0.74) | 2.9970 | 0.6330 | 0.842 / 0.108 / 0.051 |
| D) + xg_elo (produkce; multiplikátory 1.100 / 0.941) | 3.5030 | 0.5410 | 0.900 / 0.072 / 0.028 |

Pozorování: FORM_DECAY zde predikce **tlumil** (Slavia nedávné výkony méně přesné než sezónní průměr),
EWMA ji znovu posilovala — dva recency signály na stejných datech se chovaly protichůdně. xg_elo posunul
xH až +0.51 gólu (domácí Elo 1560 vs. ligový průměr 1500, n = 11) a zasáhl cap 1.10. Před opravou EWMA
byl form_score domácích 1.50 vs. po opravě 1.33 (u hostů −0.56 → −0.74) — oprava směruje váhy k
nedávným výkonům, ale vliv na agregátní metriky je malý (viz §4).

## 4. Ablační backtest

Nastavení: `python -m app.statistics.backtest --db /tmp/ablation/football.db --competition "Chance Liga" --ablation`
(stejné zápasy, stejné časové hranice, produkční `config/model_params.yaml` jako reference; pro každý zápas
jen informace dostupné před výkopem, včetně ratingů, ligového průměru, xG i xg_elo).

Jádro = góly/xG blend, ligový průměr, domácí výhoda (HOME_ADV_SPLIT/NO_SPLIT), síla soupeřů přes
celosezónní ratingy (bez recency), venue split, Dixon-Coles ρ, shrinkage priory, H2H.

**Reference před opravou EWMA (revize `1ae4a2d`):** test Brier 0.84617, validace 0.54625.
**Reference po opravě (`388bd6b`):** test Brier 0.84564, validace 0.54121. Změna je uvnitř šumu
(n = 15 na testu); oprava se ale prováděl pro správnost váh, ne pro výkon.

| Varianta | Brier dev / valid / test | 1X2 acc test | Log loss test | ΔBrier vs. ref (test, 95 % CI) |
|---|---|---|---|---|
| reference (produkce) | 0.56973 / 0.54121 / 0.84564 | 0.333 | 1.39634 | — |
| jádro | 0.58011 / 0.55764 / 0.80592 | 0.333 | 1.31693 | −0.0397 [−0.0936, 0.0141] |
| jádro + FORM_DECAY | 0.59498 / 0.54669 / 0.78989 | 0.333 | 1.28866 | −0.0558 [−0.1117, 0.0001] |
| jádro + EWMA | 0.57347 / 0.55788 / 0.82331 | 0.333 | 1.35064 | −0.0223 [−0.0627, 0.0180] |
| jádro + xg_elo | 0.56148 / 0.54984 / 0.84273 | 0.333 | 1.38797 | −0.0029 [−0.0302, 0.0244] |
| model − FORM_DECAY | 0.55538 / 0.55199 / 0.86071 | 0.333 | 1.42918 | +0.0151 [−0.0098, 0.0399] |
| model − EWMA | 0.57580 / **0.53896** / 0.82729 | 0.333 | 1.35645 | −0.0184 [−0.0351, −0.0016] |
| model − xg_elo | 0.58834 / 0.54685 / 0.80748 | 0.267 | 1.32130 | −0.0382 [−0.0785, 0.0021] |

Absence, úinava a kontextové korekce: **neověřeno** — v CSV snapshotech nejsou časově ověřitelné
předzápasové kontextové snapshoty, proto se vùbec neměřily (není substituován nulový efekt).

### Čtení výsledků (se vědomy o n = 15 na testu a n = 7 na validaci)

- Jediná varianta, jejíž párový 95% CI na testu nevychází z nuly, je **model − EWMA** (−0.0184,
  CI [−0.0351, −0.0016]) a zároveň má nejlepší validační Brier (0.53896, vybráno validací). To
  **naznačuje**, že EWMA multiplikátor může být s FORM_DECAY redundantský a model bez něj je stabilnější.
- U všech ostatních variant CI zahrnuje nulu — efekt není prokázán ani vyvrácen.
- Překvapivě dobře vychází samotné jádro a jádro + FORM_DECAY na testu, ale s n = 15 a širokým CI
  je to v souladu i s čistým šumem. **Nelze z tohoto vzorku rozhodnout.**

## 5. Doporučení po signálech

| Signál | Doporučení |
|---|---|
| FORM_DECAY (`_team_rates`) | **ponechat** (standardní recency vážení; odstranění na tomto vzorku spíše kazí Brier, i když nejisté) |
| EWMA forma (`calculate_ewma_form` multiplikátor) | **upravit/zvažit odstranění** — jediná varianta s příznivým párovým CI a nejlepší validací; ale n = 15, rozhodnutí až po produkčním běhu (§6). (Samotnou opravu vah `_ewma` ponechat — je správná dle specifikace.) |
| xg_elo | **ponechat, zatím nerozhodnout** — efekt na tomto vzorku neutrální; je to složený signál (forma + síla soupeře), neměl by se evaluovat jako čistá forma |
| absence/úinava/kontext | **neověřeno** — chybějí historické point-in-time snapshoty; nevyhodnocovat, dokud nebudou |

Žádná změna produkčních váh ani `config/model_params.yaml` nebyla provedena.

## 6. Přesný pokyn pro produkční běh (AI v CLI / uživatel)

Na produkčním stroji (~600+ zápasů v `database/football.db`, read-only) spustit:

```bash
cd ~/FootballAnalysisEngine
python3 -m app.statistics.backtest --db database/football.db --competition "Chance Liga" --ablation \
  --report docs/backtest_ablation_production.json
```

- Vyhodnotit pouze varianty s n_valid ≥ 30; rozhodují validační část, test jen informativně.
- Pokud i na produkci vyjde `full_minus_ewma` nejlepší na validaci s párovým CI pod nulou i na testu,
  navrhnout odstranění (ne vypnutí) EWMA multiplikátoru jako Rule 5 bod pro uživatele.

## 7. Co zůstává otevřené

- Bod ř. 15 (dvojité započtení formy): překryv potvrzen popisem a ablací, **neuzavřen** — výsledek není
  na lokálním vzorku průkazný a produkční běh chybí.
- Bod ř. 18 (EWMA test): **uzavřen** — implementační bug opraven, 9 testů, plná regrese 1098/1 skip.
- Kalibrace variant: `config/calibration_params.json` stále neexistuje (málo out-of-sample predikcí),
  proto všechny varianty běžely nekalibrovaně — shodně pro všechny, srovnatelné.


## 8. Produkční ověření (doplněno 15. 12. 2026)

Zdroj: `docs/backtest_ablation_production.json` (commit `e5bac70`, běh 15. 12. 2026 22:17 UTC),
produkční `database/football.db`, Chance Liga, tuned params (model_params.yaml), 654 zápasů
(dev 366: 2018-08 – 2021-01, validace 91: 2021-01 – 2021-04, test 197: 2021-04 – 2026-12).

| Varianta | Brier dev / valid / test | 1X2 acc test | Log loss test | ΔBrier vs. ref (test, 95 % CI) |
|---|---|---|---|---|
| reference (produkce) | 0.60355 / 0.60606 / 0.58935 | 0.558 | 0.98672 | — |
| jádro | 0.60430 / **0.59279** / 0.59990 | 0.548 | 1.00288 | +0.01056 [−0.00486, +0.02598] |
| jádro + FORM_DECAY | 0.60126 / 0.60335 / 0.59354 | 0.569 | 0.99223 | +0.00420 [−0.00467, +0.01306] |
| jádro + EWMA | 0.60656 / 0.59535 / 0.59892 | 0.548 | 1.00214 | +0.00957 [−0.00423, +0.02337] |
| jádro + xg_elo | 0.60430 / 0.59279 / 0.59611 | 0.553 | 0.99640 | +0.00676 [−0.00610, +0.01961] |
| model − FORM_DECAY | 0.60656 / 0.59535 / 0.59580 | 0.553 | 0.99698 | +0.00646 [−0.00535, +0.01827] |
| model − EWMA | 0.60126 / 0.60335 / **0.58926** | 0.564 | 0.98551 | −0.00009 [−0.00328, +0.00311] |
| model − xg_elo | 0.60355 / 0.60606 / 0.59298 | 0.569 | 0.99211 | +0.00363 [−0.00301, +0.01027] |

Interpretace (n = 197 na testu, n = 91 na validaci):

- **EWMA multiplikátor: měřitelný přínos ≈ 0.** Párový rozdíl model − EWMA proti produkci na testu
  je −0.00009 s ústahněným CI [−0.0033, +0.0031] — statisticky nula. Na validaci je varianta bez EWMA
  nepatrně lepší (0.60335 vs. 0.60606), přidání EWMA k jádru validaci naopak zhorošuje (0.59535 vs.
  jádro 0.59279). EWMA tedy nepomáhá, ale ani nevadí — její odstranění není prokázané zlepšení,
  je to čisté zjednodušení modelu (snižuje dvojí započtení recency signálu).
- **xg_elo: slabě kladný, nejistý.** Bez něj je test Brier horší (+0.0036, CI zahrnuje nulu). Ponechat.
- **FORM_DECAY: slabě kladný, nejistý.** Bez něj je test horší (+0.0065). Ponechat.
- **Jádro vyhrálo validaci (0.59279), ale na testu je horší než reference** (+0.0106) — klasické
  přeladění na validační část; plný model je stabilnější. To potvrzuje nerozhodovat podle jedné
  validační části.
- Pozor: validační část je chronologicky stará (2021) kvůli 56/14/30 děleni 654 zápasů — při
  dalším rozhodování zvážit posun dělení (např. větší validační okno z nedávných sezón).
- Absence/úinava/kontext: dál neověřeno (produkční backtest nemá historické kontextové snapshoty).

### Aktualizované doporučení po produkčním ověření

| Signál | Doporučení |
|---|---|
| FORM_DECAY | ponechat |
| EWMA forma (multiplikátor) | **neutrální** — odstranit lze jako zjednodušení bez měřitelné ztráty (Rule 5 rozhodnutí uživatele); výkonově to není ani zlepšení, ani zhoršení |
| xg_elo | ponechat (složený signál, slabě kladný) |
| absence/úinava/kontext | stále neověřeno — vyžaduje point-in-time snapshoty |

**Rozhodnutí uživatele (15. 12. 2026, varianta A):** EWMA multiplikátor odstraněn z produkce, model verze zvýšena na `poisson-dc-context-v8`. `FormEngine.calculate_ewma_form` zůstává jako informativní faktor ve `factors.ewma_form`; ablační přepínač `ewma_form` byl z relevančních variant odstraněn. Související TODO bod (dvojí započtení formy) tímto uzavřen.


## 9. Experimentální Dixon-Coles MLE ratingy (16. 12. 2026)

Navazující TODO bod `[Přesnost tipů - score_predictor / opponent_ratings]`: heuristický
3-iterační výpočet síly soupeřů nemá časový úbytek (starý zápas váží stejně jako
včerejší). Byl implementován experimentální časově vážený Dixon-Coles MLE odhad:

- **Implementace:** `app/statistics/team_rating.py::compute_dc_mle_ratings` — vážená
  maximum likelihood (Poisson, log-link) s exponenciálním poklesem váh zápasů podle
  stáří (`exp(-xi * dny)`, výchozí `xi = 0.0030/den`, poloviční váha po ~231 dnech).
  Uzavřené kroky koordinátního ascentu (monotonní konvergence), čistý Python bez
  numpy/scipy. Symetrický model bez samostatného členu domácí výhody (tu řeší
  downstream venue split v `_team_rates`), stejná shrinkage a limity jako heuristika.
  Cutoff-safe: počítá vždy jen z dodaných zapasů; reference pro váhy je nejnovější zápas.
- **Zapnutí:** rating engine `dc_mle` (`sp.set_rating_engine("dc_mle")`); výchozí
  `"heuristic"` = produkční chování. Ablační varianty `dc_mle` (plný model s MLE
  ratingy) a `core_dc_mle` (jádro + MLE ratingy) v `backtest.py --ablation`.
- **Testy:** `tests/statistics/test_dc_mle_ratings.py` (7 testů) — pořadí ratingů podle
  vstřelených/inkasovaných gólů, přednost nedávné formy při úbytku, nulový xi = rovnoměrné
  váhy, prázdné/neplatné vstupy, normalizace a limity, přepnutí enginu mění predikci a
  reset vrací produkci.
- **Lokální ablace (temp DB, 91 zápasů Chance Ligy, 48 vyhodnotitelných, test n=15):**

| Varianta | Brier dev | Brier valid | Brier test | ΔBrier test vs. ref. | CI95 |
|---|---|---|---|---|---|
| reference (produkce) | 0.57580 | 0.53896 | 0.82729 | — | — |
| dc_mle | 0.57765 | 0.53457 | 0.81554 | −0.01175 | [−0.02995, +0.00645] |
| core_dc_mle | 0.58343 | 0.55291 | 0.79339 | −0.03390 | [−0.08276, +0.01495] |

- **Závěr: zatím nerozhodnout.** `dc_mle` vyhrál validační část (0.53457 vs. 0.53896)
  a na testu je směrověně lepší, ale při n=15 je CI široké a zahrnuje nulu — není to
  průkazné zlepšení. Produkční výchozí zůstává `"heuristic"`. Pro rozhodnutí je
  potřeba produkční ablace všech variant (příkaz níže) na větším vzorku.

**Příkaz pro produkční ověření (AI v CLI, read-only DB):**
`python -m app.statistics.backtest --competition "Chance Liga" --ablation --report docs/backtest_ablation_dc_mle.json`
(nyní zahrnuje i varianty `dc_mle` a `core_dc_mle`; výchozí produkce se nijak nemění).


## 10. Produkční ověření DC MLE ratingů (16. 12. 2026, AI v CLI)

Produkční ablace na plném DB (654 zápasů Chance Ligy, tuned params; report
`docs/backtest_ablation_dc_mle.json`, commit `f0a6f9b`; segmenty dev 366 / valid 91 / test 197,
test 2021-04–2026-12):

| Varianta | Engine | Brier valid | Brier test | ΔBrier test vs. ref. (n=197) | CI95 |
|---|---|---|---|---|---|
| reference | heuristic | 0.60335 | 0.58926 | — | — |
| dc_mle | dc_mle | 0.59759 | 0.58995 | +0.00069 | [−0.0062, +0.00758] |
| core_dc_mle | dc_mle | 0.58824 | 0.59951 | +0.01025 | [−0.00519, +0.02569] |

- **dc_mle vs. reference: měşitelný přínos ≈ 0.** Párový rozdíl na testu +0.00069 s
  CI zahrnujícím nulu, bodový odhad márně horší. Časové vážení ratingů při výchozím
  `xi = 0.0030/den` nepřináší zlepšení proti nečasově vážené heuristice.
- **core_dc_mle vyhrál validaci (0.58824), ale na testu je horší** (+0.01025, CI zahrnuje
  nulu) — stejný přeladění na validační část jako "core" v §8. Nerozhodovat podle jedné
  validační části se opět potvrdilo.
- **Závěr (17. 12. 2026):** nahrazení heuristických ratingů MLE není prokázané; produkční
  výchozí zůstává `"heuristic"`. `compute_dc_mle_ratings` zůstává jako experimentální
  engine (`dc_mle`) pro budoucí přeladění (např. ladění `xi` jen na validační části, nebo
  znovuvyhodnocení po přibití dalších sezón). TODO bod [Přesnost tipů - opponent_ratings]
  tímto uzavřen s vyhodnocením.
