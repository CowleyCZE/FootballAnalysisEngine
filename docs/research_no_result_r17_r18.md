# Diagnostika `NO_RESULT` u běhů 17. a 18. kola Chance Ligy

Datum: 6. 12. 2026  
Rozsah: Read-only diagnostika databáze `database/football.db`, logů `logs/worker_kolo17.log` a `logs/worker_kolo18.log` a konfigurací `config/research_queries.yaml` / `config/research_strategy.yaml` (bod 3 z `opravy-todo.md`).

---

## 1. Souhrnná tabulka běhů (17. a 18. kolo)

Všechny analyzované běhy (`pipeline_runs` ID 38–52, `runs.status = UNRESOLVED`, `pipeline_runs.state = UNRESOLVED`, `cycle = 3/3`) skončily chybou pokrytí:  
`Coverage check failed and max cycles reached: Chybí dokončení povinných domén: TEAM_PROFILE_HOME, TEAM_PROFILE_AWAY, Celkové coverage (0.6) nedosahuje požadované hranice (0.8).`

V každém z 15 běhů bylo vytvořeno **26 jobů** (`RESEARCH`: 17 `SUCCESS` + 2 `FAILED`, `STATISTICS`: 1 `SUCCESS`, `AI_ANALYSIS`: 3 `SUCCESS`, `AUDIT`: 3 `SUCCESS`) a **20 `research_tasks`** (14 v 1. cyklu + po 3 opravných úlohách `TEAM_PROFILE_HOME`, `TEAM_PROFILE_AWAY`, `GENERAL` ve 2. a 3. cyklu).

| match_id | Zápas (týmy) | Kolo | run_id | jobs stav | task stav | Kategorie příčiny | Důkaz (krátký úryvek) | Navrhovaná oprava (jen doporučení) |
|---:|---|---:|---|---|---|---|---|---|
| #737 | FK Pardubice – Slavia Praha | 17 | *(chybí – viz sekce 2)* | 0 jobů | 0 tasků | *(nespuštěno)* | Zápas `#737` měl výkop `2026-12-04T16:00:00+00:00` (před startem dávky `2026-12-05T02:36:11Z`), `status=RESOLVED` | Není chyba; dávka 17. kola spouštěla jen neodehrané zápasy |
| #738 | FC Slovan Liberec – FC Zbrojovka Brno | 17 | `20261205_023611_M738_b1ef` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Identitní/relevanční filtr vyřadil 10 výsledků` (`Official FC Barcelona Website`, `RAFC`) | Odstranit zkratky `FC`/`SK`/`FK`/`AC` z vyhledávacího dotazu nebo citovat název + přidat `Chance Liga` / `česky` |
| #739 | SK Sigma Olomouc – SK Artis Brno | 17 | `20261205_023611_M739_6d74` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Identitní/relevanční filtr vyřadil 10 výsledků` (`SK Beveren`, `sk.com/en` timeout) | Totéž – bez prefixu `SK`, preferovat české dotazy a domény |
| #961 | Slovácko – Jablonec | 17 | `20261205_023611_M961_19d0` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(a)** chyba dotazu/enginu (+ **(d)** šablona) | `SearXNG nevrátil žádné raw výsledky ... duckduckgo (Suspended: access denied); yahoo (HTTP error)` | Omezit počet dotazů, přidat backoff a zdravé lokální/CZ enginy |
| #741 | AC Sparta Praha – FK Mladá Boleslav | 17 | `20261205_023611_M741_1360` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(a)** chyba enginu + **(b)** identita (`AC`→Coolblue, `FK`→Kompas) | `Coolblue - air conditioners`, `Farmacotherapeutisch Kompas`, prázdné SearXNG dotazy | Odstranit `AC`/`FK` z dotazu, české klíčové slovo `fotbal` / `Chance Liga` |
| #742 | Bohemians 1905 – Zlín | 17 | `20261205_023611_M742_01f7` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(a)** chyba dotazu/enginu (+ **(d)** šablona) | `duckduckgo (CAPTCHA); yahoo (Suspended: HTTP error)` | Backoff + rotace dotazů místo opakování stejné anglické šablony |
| #743 | FC Viktoria Plzeň – FK Teplice | 17 | `20261205_023611_M743_4d86` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Official FC Barcelona Website`, `Farmacotherapeutisch Kompas` (10/10 vyřazeno) | České dotazy s aliasem bez `FC`/`FK` (`Viktoria Plzeň`, `Teplice`) |
| #744 | FC Baník Ostrava – FC Hradec Králové | 17 | `20261205_023611_M744_37d6` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Identitní/relevanční filtr vyřadil 10 výsledků` (`Official FC Barcelona Website`, `RAFC`) | České dotazy bez `FC` + explicitní `Chance Liga` |
| #745 | FK Mladá Boleslav – FK Pardubice | 18 | `20261205_200735_M745_413a` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Farmacotherapeutisch Kompas` (10/10 vyřazeno u obou týmů) | České dotazy bez `FK`, přidat `fotbal` / `Chance Liga` |
| #746 | SK Artis Brno – FC Baník Ostrava | 18 | `20261205_200735_M746_0d05` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Skyscanner`, `FC Ultimate Team Web App` (10/10 vyřazeno) | České dotazy bez `SK`/`FC` + kontext soutěže |
| #747 | FC Hradec Králové – FC Zbrojovka Brno | 18 | `20261205_200735_M747_8a81` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `FC Ultimate Team Web App` (10/10 vyřazeno) | České dotazy bez `FC` + `Chance Liga` |
| #962 | SK Sigma Olomouc – Slovácko | 18 | `20261205_200735_M962_8d3a` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita (domácí) + **(a)** SearXNG prázdné/šum (hosté) | Domácí: `Skyscanner`; Hosté: `Snapchat` / prázdné výsledky | České dotazy bez `SK` + zdravé enginy |
| #749 | Jablonec – Bohemians 1905 | 18 | `20261205_200735_M749_c518` | 24 SUCCESS, 2 FAILED | 2 SUCCESS (`STATISTICS`, `HEAD_TO_HEAD`), 18 `NO_RESULT` | **(a)** SearXNG prázdné/šum (+ **(d)** šablona) | `YouTube Help`, `Coolblue` + prázdné SearXNG dotazy u `TEAM_PROFILE_*` | České dotazy s `fotbal` / `Chance Liga`, backoff při výpadku enginů |
| #750 | Slavia Praha – FC Slovan Liberec | 18 | `20261205_200735_M750_6b84` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(a)** SearXNG výpadek (domácí) + **(b)** identita (hosté) | Domácí: `duckduckgo (CAPTCHA)/yahoo (HTTP error)`; Hosté: `FC Ultimate Team` | České dotazy bez `FC` + backoff při CAPTCHA |
| #751 | Zlín – FC Viktoria Plzeň | 18 | `20261205_200735_M751_d374` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(a)** SearXNG výpadek (domácí) + **(b)** identita (hosté) | Domácí: `duckduckgo (CAPTCHA)/timeout`; Hosté: `FC Ultimate Team` (9/10 vyřazeno) | České dotazy bez `FC` + backoff |
| #752 | FK Teplice – AC Sparta Praha | 18 | `20261205_200735_M752_3248` | 24 SUCCESS, 2 FAILED | 1 SUCCESS (`STATISTICS`), 19 `NO_RESULT` | **(b)** identita / relevance (+ **(d)** šablona) | `Farmacotherapeutisch Kompas` (`FK`), `Coolblue air conditioners` (`AC`) | Odstranit `FK`/`AC` z dotazu, přidat `fotbal` / `Chance Liga` |

---

## 2. Záhada 8. běhu 17. kola

V databázi `database/football.db` existuje všech **8 zápasů 17. kola Chance Ligy** (plánovaných na 4.–6. 12. 2026):

```sql
SELECT m.id, th.name, ta.name, m.scheduled_at, m.status
FROM matches m
JOIN teams th ON m.home_team_id = th.id
JOIN teams ta ON m.away_team_id = ta.id
WHERE m.competition = 'Chance Liga' AND m.scheduled_at >= '2026-12-04' AND m.scheduled_at <= '2026-12-07';
```

Osmý zápas je **`#737` FK Pardubice vs Slavia Praha** (`scheduled_at = 2026-12-04T16:00:00+00:00`, `status = RESOLVED`).  
Ověření v tabulkách běhů a fronty:
- `SELECT COUNT(*) FROM pipeline_runs WHERE match_id = 737` → **`0`**
- `SELECT COUNT(*) FROM match_predictions WHERE match_id = 737` → **`0`**
- `SELECT COUNT(*) FROM jobs WHERE match_id = 737` → **`0`**
- `SELECT COUNT(*) FROM research_tasks WHERE match_id = 737` → **`0`**

**Příčina:** Dávka pro 17. kolo (`20261205_023611_*`) byla spuštěna až `2026-12-05T02:36:11Z` (v sobotu ráno 5. 12.), tedy **přes 10 hodin po výkopu** zápasu `#737` (4. 12. 17:00 SEČ). Zápas `#737` již proběhl/skončil a nebyl do dávky neodehraných zápasů vůbec zařazen. Nejde tedy o ztracený ani odložený běh v DB.

---

## 3. Kategorie příčin (`(a)`–`(f)`)

Rozdělení 15 dokončených běhů podle primární příčiny selhání povinných domén `TEAM_PROFILE_HOME` / `TEAM_PROFILE_AWAY`:

- **(b) Identita týmu / relevanční filtr – 8 běhů čistě** (`#738, #739, #743, #744, #745, #746, #747, #752`) **+ 3 smíšené s (a)** (`#962, #750, #751`):
  - V době běhů obsahovaly anglické dotazy plný název z DB včetně prefixů `FC`, `SK`, `FK`, `AC`. Vyhledávače v SearXNG (`language=all`) vrátily 10 surových výsledků cílících na tyto zkratky místo českého klubu (`Official FC Barcelona Website`, `FC Ultimate Team`, `SK Beveren`, `Farmacotherapeutisch Kompas` = FK, `Coolblue air conditioners` = AC).
  - Identitní/relevanční filtr správně vyřadil **10/10** (resp. 9/10 + 1 sportovní filtr) výsledků jako nerelevantní → `documents_count: 0` → `NO_RESULT`.
- **(a) Chyba dotazu / enginu (SearXNG prázdné výsledky) – 4 běhy čistě** (`#961, #741, #742, #749`) **+ 3 smíšené s (b)**:
  - U týmů bez dvoupísmenných prefixů (`Slovácko`, `Jablonec`, `Bohemians 1905`, `Zlín`, `Slavia Praha`) nebo při rate-limitu hlásil SearXNG **0 raw výsledků** s chybami enginů: `duckduckgo (CAPTCHA / Suspended: access denied / timeout)`, `yahoo (Suspended: HTTP error)`.
- **(d) Selector / šablona dotazu – přispívající příčina u 15/15 běhů**:
  - Z `logs/worker_kolo17.log` (řádky 10–17, 66–72) je doloženo, že se v době běhů posílaly dlouhé anglické šablony (`recent form last 5 matches player goals assists minutes xG xGA`, `current season league table position points goal difference`, `manager tactics...`) a až jako 8. dotaz (případně vůbec u `FC Zbrojovka Brno`) jediný český dotaz `tabulka Chance Liga body skóre forma`.
  - Navíc opravné cykly 2 a 3 v době běhů opakovaly stejné dotazy beze změny strategie (`attempt_number = 1` u všech `research_tasks`).
- **(e) Crawler – sekundární příčina**:
  - V logu jsou doloženy dílčí chyby crawleru na nerelevantních/šumových URL (`403 Forbidden` na `fcupdate.nl`, `coolblue.be`, `acronyms.thefreedictionary.com/FK`; Playwright `Timeout 30000ms` na `fcinside.com/nl`, `sk.com/en`).
- **(c) Cutoff** a **(f) Extrakce**:
  - Nebyly primární příčinou `NO_RESULT` u `TEAM_PROFILE_*` (cutoff pouze označil výsledky jako `UNVERIFIED_DATE` se sníženou důvěrou; k parseru se ze 100 % vyřazených/prázdných profilových dotazů žádný relevantní dokument nedostal).
- **Poznámka k úspěšným úlohám:** `STATISTICS` prošla v **15/15** bězích (čte lokální `match_statistics` v DB); `HEAD_TO_HEAD` prošla navíc u `#749` (`task#769`).

---

## 4. Doporučení pro bod 5 (`config/research_queries.yaml` a `config/research_strategy.yaml`)

*(Pouze doporučení – v rámci tohoto diagnostického úkolu neprováděno.)*

1. **Normalizovat / zbavit dotazy dvoupísmenných klubových prefixů (`FC `, `SK `, `FK `, `AC `, `1.FC `)** při stavbě search query (nebo preferovat kanonický krátký alias z `config/team_aliases.yaml`, např. `"Slovan Liberec"` místo `"FC Slovan Liberec"`, `"Sparta Praha"` místo `"AC Sparta Praha"`), případně doplnit kontext `"fotbal"` / `"{competition}"` do každého dotazu. Tím se eliminuje shoda na `FC Barcelona`, `FC Ultimate Team`, `AC` (air conditioner) i `FK` (Farmacotherapeutisch Kompas).
2. **Zkrátit a lokalizovat šablony v `config/research_queries.yaml`** (což bod 5 již částečně zahájil):
   - Pro české soutěže držet krátké 3–5slovné české dotazy (`"{team_short} tabulka {competition}"`, `"{team_short} zranění sestava"`, `"{team_short} fotbal aktuálně"`) před anglickými variantami.
   - Odstranit přetížené 10slovné anglické dotazy (`player goals assists minutes xG xGA`), které vedou na prázdné výsledky nebo šum.
3. **V `config/research_strategy.yaml` snížit `max_queries` u `TEAM_PROFILE_HOME` / `TEAM_PROFILE_AWAY` z `8` na `3–4`** cílené dotazy (sníží se zátěž SearXNG a omezí spouštění `CAPTCHA`/`Suspended` na DuckDuckGo a Yahoo).

---

## ZÁVĚR — POVINNÉ SHRNUTÍ

1. **Stručný výsledek:** Analyzováno všech **15 běhů** v DB (7 běhů 17. kola + 8 běhů 18. kola), všechny skončily `UNRESOLVED` po 3 cyklech kvůli selhání `TEAM_PROFILE_HOME` a `TEAM_PROFILE_AWAY` (`coverage 0.6 < 0.8`). Rozpad primárních příčin: **(b) identita/relevanční filtr** (8 běhů čistě + 3 smíšeně), **(a) výpadek/prázdné výsledky SearXNG** (4 běhy čistě + 3 smíšeně), **(d) nevhodné dlouhé anglické šablony** (přispívající faktor u 15/15 běhů), **(e) crawler 403/timeout** (sekundární na šumových URL); **(c) cutoff** a **(f) extrakce** nebyly příčinou `NO_RESULT`. Záhada 8. běhu 17. kola vyřešena: jde o zápas `#737` (FK Pardubice – Slavia Praha, výkop `2026-12-04T16:00:00Z`), který už proběhl před spuštěním dávky `2026-12-05T02:36:11Z`, proto nemá žádný run, job ani task.
2. **Chybějící / nepřístupné soubory:** Všechny požadované vstupy byly dostupné lokálně (`database/football.db` v režimu `ro`, `logs/worker_kolo17.log`, `logs/worker_kolo18.log`, `config/research_queries.yaml`, `config/research_strategy.yaml`). Nebylo potřeba žádat uživatele o žádné další soubory ani logy.
3. **Zjištění o databázi pro hlavní chat AI:**
   - Tabulka `runs` **neobsahuje** sloupec `match_id` (má `id, run_id, status, started_at, finished_at, pipeline_version, config_hash, created_at`); vazba na `match_id`, `state`, `cycle`, `max_cycles`, `data_cutoff_at` a `error_text` je v tabulce `pipeline_runs`.
   - Tabulky `research_sessions`, `research_queries`, `source_candidates` jsou v DB naplněny ze starších běhů (`915 / 3150 / 8186` řádků), ale pro běhy 17. a 18. kola (`20261205_023611_*`, `20261205_200735_*`) mají **0 záznamů** (`research_sessions` pro `run_id` neobsahuje záznam – diagnostika průchodu probíhala přes `jobs.result_json` / `jobs.error_text`).
   - Počty v DB před i po analýze beze změny: `matches=928`, `runs=76`, `pipeline_runs=52`, `jobs=1067`, `research_tasks=867`.
   - Každý z 15 běhů má `26` jobů (`RESEARCH`: 17 `SUCCESS` + 2 `FAILED`, `STATISTICS`: 1 `SUCCESS`, `AI_ANALYSIS`: 3 `SUCCESS`, `AUDIT`: 3 `SUCCESS`) a `20` `research_tasks` (19 `NO_RESULT` + 1 `SUCCESS` u 14 běhů; 18 `NO_RESULT` + 2 `SUCCESS` u `#749`).
4. **Doporučení dalších kroků pro bod 5:** Odstranit dvoupísmenné klubové prefixy (`FC`/`SK`/`FK`/`AC`) z vyhledávacích dotazů (použít krátký alias + `"fotbal"` / `"{competition}"`), zkrátit šablony na 3–5 slov v češtině a snížit `max_queries` pro `TEAM_PROFILE_*` z `8` na `3–4`, čímž klesne rate-limit/CAPTCHA v SearXNG i počet falešných shod v identitním filtru.
