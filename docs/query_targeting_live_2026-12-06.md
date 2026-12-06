# Query Targeting Live Integration Report — 2026-12-06

## Zápas a parametry
- **Zápas:** `#741` — `AC Sparta Praha` vs `FK Mlada Boleslav` (17. kolo, `Chance Liga`)
- **Cutoff (`scheduled_at`):** `2026-12-05T17:00:00+00:00`
- **Nástroje:** `QueryBuilder.build_queries` + `SearchEngine.search` (živý SearXNG)

## `TEAM_PROFILE_HOME` (`AC Sparta Praha`)

| # | Dotaz | Raw | Sport | Cutoff | Identity | Relevance | Final |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | `Sparta Praha fotbal tabulka Chance Liga` | 20 | 20 | 20 | 0 | 0 | 0 |
| 2 | `Sparta Praha injury team news 2026-12-05` | 20 | 17 | 17 | 0 | 0 | 0 |
| 3 | `Sparta Praha team news injuries` | 20 | 18 | 18 | 0 | 0 | 0 |
| 4 | `Sparta Praha zranění suspendace sestava` | 10 | 10 | 10 | 0 | 0 | 0 |
| 5 | `Sparta Praha recent form results` | 10 | 10 | 10 | 0 | 0 | 0 |
| 6 | `Sparta Praha league table statistics` | 10 | 10 | 10 | 0 | 0 | 0 |
| 7 | `Sparta Praha fotbal aktuální zprávy` | 10 | 10 | 10 | 0 | 0 | 0 |
| 8 | `Sparta Praha league table position` | 10 | 10 | 10 | 0 | 0 | 0 |
| 9 | `Sparta Praha official club website` | 10 | 10 | 10 | 0 | 0 | 0 |

- **Součet:** `120` raw, `115` po sport/cutoff filtru, `0` po identitním filtru (`final = 0`).
- **Poznámka:** Mezi vyřazenými výsledky v `identity_dropped_samples` byly i relevantní zdroje (např. `https://sparta.cz/cs/zapasy/1-muzi-a/tabulka`, `https://www.chanceliga.cz/tabulka`, `https://www.eurofotbal.cz/kluby/cesko/sparta-praha/zapasy/chance-liga-2026-2027/`).

## `TEAM_PROFILE_AWAY` (`FK Mlada Boleslav`)

| # | Dotaz | Raw | Sport | Cutoff | Identity | Relevance | Final |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | `Mladá Boleslav fotbal tabulka Chance Liga` | 0 | 0 | 0 | 0 | 0 | 0 |
| 2 | `Mladá Boleslav injury team news 2026-12-05` | 4 | 4 | 4 | 0 | 0 | 0 |
| 3 | `Mladá Boleslav team news injuries` | 10 | 10 | 10 | 0 | 0 | 0 |
| 4 | `Mladá Boleslav zranění suspendace sestava` | 0 | 0 | 0 | 0 | 0 | 0 |
| 5 | `Mladá Boleslav recent form results` | 0 | 0 | 0 | 0 | 0 | 0 |
| 6 | `Mladá Boleslav league table statistics` | 0 | 0 | 0 | 0 | 0 | 0 |
| 7 | `Mladá Boleslav fotbal aktuální zprávy` | 10 | 2 | 2 | 0 | 0 | 0 |
| 8 | `Mladá Boleslav league table position` | 10 | 9 | 9 | 0 | 0 | 0 |
| 9 | `Mladá Boleslav official club website` | 0 | 0 | 0 | 0 | 0 | 0 |

- **Součet:** `34` raw, `25` po sport/cutoff filtru, `0` po identitním filtru (`final = 0`).
- **Chyby enginů:** `duckduckgo (CAPTCHA)`, `yahoo (Suspended: HTTP error)`.

## Závěr
Žádná z 18 šablon nevrátila ověřitelný výsledek (`final = 0` u všech):
1. U `TEAM_PROFILE_HOME` je hlavní brzdou příliš přísný identitní filtr (vyřazuje i `sparta.cz` a `eurofotbal.cz/kluby/cesko/sparta-praha/`).
2. U `TEAM_PROFILE_AWAY` se navíc projevil výpadek `duckduckgo (CAPTCHA)` a `yahoo (HTTP error)` u 5 z 9 dotazů.

---

## Opakovaný živý běh — produkční parametry `SearchEngine.search` (TODO 23)

- **Parametry volání (shodné s `ResearchEngine._search_one`):** `team=<název subjektu>`, `home_team=None`, `away_team=None`, `competition=None`, `data_cutoff_at=2026-12-05T17:00:00+00:00`.

### `TEAM_PROFILE_HOME` (`team="AC Sparta Praha"`)

| # | Dotaz | Raw | Sport | Cutoff | Identity | Final |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `Sparta Praha fotbal tabulka Chance Liga` | 10 | 10 | 10 | 10 | 10 |
| 2 | `Sparta Praha injury team news 2026-12-05` | 10 | 10 | 10 | 10 | 10 |
| 3 | `Sparta Praha team news injuries` | 10 | 10 | 10 | 10 | 10 |
| 4 | `Sparta Praha zranění suspendace sestava` | 10 | 10 | 10 | 10 | 10 |
| 5 | `Sparta Praha recent form results` | 10 | 10 | 10 | 10 | 10 |
| 6 | `Sparta Praha league table statistics` | 10 | 10 | 10 | 10 | 10 |
| 7 | `Sparta Praha fotbal aktuální zprávy` | 10 | 10 | 10 | 10 | 10 |
| 8 | `Sparta Praha league table position` | 10 | 10 | 10 | 10 | 10 |
| 9 | `Sparta Praha official club website` | 10 | 10 | 10 | 10 | 10 |

- **Součet:** `90` raw, `90` sport, `90` cutoff, `90` identity (`final = 90`).
- **`identity_dropped_samples`:** `[]` (žádné výsledky nebyly vyřazeny identitním filtrem; `sparta.cz` ani `eurofotbal.cz` už nepadají pod identitní práh).
- **Chyby enginů:** `duckduckgo (CAPTCHA)`, `yahoo (HTTP error / Suspended: HTTP error)` na všech 9 dotazech.

### `TEAM_PROFILE_AWAY` (`team="FK Mlada Boleslav"`)

| # | Dotaz | Raw | Sport | Cutoff | Identity | Final |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `Mladá Boleslav fotbal tabulka Chance Liga` | 0 | 0 | 0 | 0 | 0 |
| 2 | `Mladá Boleslav injury team news 2026-12-05` | 10 | 7 | 7 | 0 | 0 |
| 3 | `Mladá Boleslav team news injuries` | 10 | 1 | 1 | 0 | 0 |
| 4 | `Mladá Boleslav zranění suspendace sestava` | 10 | 10 | 10 | 0 | 0 |
| 5 | `Mladá Boleslav recent form results` | 0 | 0 | 0 | 0 | 0 |
| 6 | `Mladá Boleslav league table statistics` | 0 | 0 | 0 | 0 | 0 |
| 7 | `Mladá Boleslav fotbal aktuální zprávy` | 0 | 0 | 0 | 0 | 0 |
| 8 | `Mladá Boleslav league table position` | 0 | 0 | 0 | 0 | 0 |
| 9 | `Mladá Boleslav official club website` | 10 | 10 | 10 | 0 | 0 |

- **Součet:** `40` raw, `28` sport, `28` cutoff, `0` identity (`final = 0`).
- **`identity_dropped_samples`:**
  - Dotaz #2 (7 vyřazených): např. `辐射 新维加斯 NCR保护总统的任务，附加任务_百度知道 <https://zhidao.baidu.com/question/284138407.html>`
  - Dotaz #3 (1 vyřazený): `[原创]Office公式编辑插件Aurora答疑 - 百度经验 <https://jingyan.baidu.com/article/49ad8bce72af315834d8fa9c.html>`
  - Dotaz #4 (10 vyřazených): např. `Girlfriend and no knickers - Page 2 — Digital Spy <https://forums.digitalspy.com/discussion/1292172/girlfriend-and-no-knickers/p2>`
  - Dotaz #9 (10 vyřazených): např. `Instagram <https://www.instagram.com/>`, `Help Center <https://help.instagram.com/>`
- **Chyby enginů:** `duckduckgo (CAPTCHA / Suspended: access denied)` a `yahoo (HTTP error / Suspended: HTTP error)` na všech 9 dotazech; zbývající enginy vrátily nerelevantní šum, který identitní filtr správně zachytil.

### Závěr (TODO 23)
- `TEAM_PROFILE_HOME` dosáhl `final = 90 > 0` (`10/10` na každý z 9 dotazů) bez jediného vyřazení identitním filtrem (`identity_dropped_samples = []`).
- `TEAM_PROFILE_AWAY` měl `final = 0` kvůli výpadku `duckduckgo`/`yahoo` a nerelevantním raw výsledkům ze zbývajících enginů, které identitní filtr korektně odfiltroval.
