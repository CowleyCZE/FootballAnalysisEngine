# Team Profile Query Lab Live Test Report (2026-12-13)

- **HEAD SHA (před laděním):** `531cb49`
- **Commit ladění šablon:** `90eee75`

## KROK 2 — Kompletní tabulka Query Lab (`SK Sigma Olomouc`, `Chance Liga`)

| Dotaz | `count` | `identity_pass` | Top domény | Top `conf` |
|---|---:|---:|---|---:|
| `Sigma Olomouc fotbal aktuální zprávy` | 10 | 10 | `sigmafotbal.cz`(2), `livesport.cz`(2), `eurofotbal.cz`(2), `idnes.cz`(1) | 0.550 |
| `Sigma Olomouc league table position` | 10 | 10 | `tribuna.com`(2), `sigmafotbal.cz`(1), `uefa.com`(1) | 0.550 |
| `Sigma Olomouc soupiska Chance Liga` (RAW) | 10 | 10 | `chanceliga.cz`(2), `sigmafotbal.cz`(2), `en.chanceliga.cz`(2), `idnes.cz`(1) | 0.550 |
| `Sigma Olomouc sigmafotbal` (RAW) | 10 | 10 | `sigmafotbal.cz`(2), `livesport.cz`(2), `en.wikipedia.org`(1) | 0.250 |
| `Sigma Olomouc fotbal tabulka výsledky` | 10 | 9 | `livesport.cz`(2), `sigmafotbal.cz`(2), `ruik.cz`(2), `eurofotbal.cz`(1) | 0.550 |
| `Sigma Olomouc injury team news` | 10 | 9 | `sigmafotbal.cz`(2), `transfermarkt.com`(1), `ooscore.com`(1) | 0.250 |
| `Sigma Olomouc team news statistics` | 10 | 9 | `transfermarkt.com`(2), `soccerstats.com`(1), `soccerway.com`(1), `footystats.org`(1) | 0.550 |
| `Sigma Olomouc recent form results` | 10 | 9 | `soccerstats.com`(2), `predictz.com`(2), `flashscore.com`(1) | 0.250 |
| `SK Sigma Olomouc kader` (RAW) | 10 | 9 | `transfermarkt.com`(2), `sigmafotbal.cz`(2), `livesport.cz`(1) | 0.550 |
| `Sigma Olomouc official club website` | 10 | 8 | `sigmafotbal.cz`(2), `sksigma.cz`(1), `hc-olomouc.cz`(1) | 0.250 |
| `Sigma Olomouc fotbal tabulka Chance Liga` (RAW) | 10 | 8 | `sigmafotbal.cz`(2), `livesport.cz`(2), `chanceliga.cz`(2), `eurofotbal.cz`(1) | 0.550 |
| `Sigma Olomouc transfermarkt` (RAW) | 10 | 8 | `transfermarkt.com`(6), `transfermarkt.us`(2), `transfermarkt.fr`(1) | 0.550 |
| `Sigma Olomouc zranění suspendace sestava` | 10 | 5 | `olomoucky.denik.cz`(2), `livesport.cz`(2), `sigmafotbal.cz`(2), `ruik.cz`(1) | 0.250 |

## KROK 3 — Závěr z dat
- Všech 13 dotazů dosáhlo `identity_pass >= 5` a legitimních fotbalových domén.
- Nejslabší z původních šablon byla `{home_team} zranění suspendace sestava` (`identity_pass=5`, `conf=0.250`).
- Naopak `{home_team} soupiska {competition}` (`identity_pass=10`, `conf=0.550`) a `{home_team} fotbal tabulka {competition}` (`identity_pass=8`, `conf=0.550`) vracely přímo `chanceliga.cz`, `sigmafotbal.cz`, `idnes.cz`, `livesport.cz`, `eurofotbal.cz`.

## KROK 4 — Ladění šablon, testy a živé ověření
- **Změna `config/research_queries.yaml` (`TEAM_PROFILE.discovery_cs`):**
  - `"{home_team} soupiska {competition}"`
  - `"{home_team} fotbal tabulka {competition}"`
  - `"{home_team} fotbal aktuální zprávy"`
- **Offline render (`query_lab.py --teams "SK Sigma Olomouc,FK Teplice" --domains TEAM_PROFILE`):** OK (8 dotazů).
- **Testy (`python3 -m pytest tests/research tests/scripts -p no:seleniumbase -q`):** **338 passed**, 2 failed (`tests/research/test_http_client_deadline.py` kvůli chybějícímu pluginu `pytest-asyncio` v prostředí).
- **Živý `TEAM_PROFILE` job (`team_id = 9`, `run_id = 20261211_230254_T9_6b70`, `runs.id = 146`):**
  - **Stav:** **`SUCCESS`**, `reason_code`: `None`
  - **Claims:** **`26` `VALID`** (`0` `REJECTED`, `0` falešných Sigma/optics/bike domén)
  - **Domény:** `www.transfermarkt.com` (6), `footystats.org` (5), `www.livesport.cz` (2), `injuriesandsuspensions.com` (2), `us.soccerway.com` (1), `www.apwin.com` (1), `www.eurofotbal.cz` (1), `www.soccermag.com` (1), `the-soccer-legends.com` (1), `www.flashscore.com` (1).
