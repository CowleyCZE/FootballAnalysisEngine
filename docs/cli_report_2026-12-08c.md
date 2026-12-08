# Content Diagnostics Report — 2026-12-08 (commit `756908b`)

## 1. Přímý test SearXNG (`curl http://127.0.0.1:8080/search?q=...&format=json`)
- **`Teplice+fotbal`**: **10** výsledků (všechno nesouvisející šum/spam z Bingu):
  - `Manage caption settings - Computer - YouTube Help | https://support.google.com/youtube/answer/100078?hl=en&co=GENIE.Platform%3DDesktop`
  - `Results for "yt decoy" - Ebikes - Mountain For Sale | Buy ... - Pinkbike | https://www.pinkbike.com/buysell/list/?region=3&q=yt+decoy&page=1&category=74`
  - `YouTube Help | https://support.google.com/youtube/?Hl=en`
  - `The YT Decoy X is a 160mm Travel Avinox M2S Powered eMTB | https://www.pinkbike.com/news/the-yt-decoy-x-is-their-160-mm-travel-avinox-m2s-powered-emtb.html`
  - `管理 YouTube 頻道的個人資料 | https://support.google.com/youtube/answer/2657964?hl=zh-Hant&co=GENIE.Platform%3DDesktop`
- **`Mlad%C3%A1+Boleslav+fotbal`**: **0** výsledků
- **`Pardubice+fotbal`**: **0** výsledků

## 2. DB diagnostika pro `20261208_174307_M745_0306`
- **a) `FALLBACK` `result_count`**:
  - `('Mladá Boleslav football', 0, 18)`
  - `('Mladá Boleslav fotbal', 0, 18)`
  - `('Pardubice football', 0, 18)`
  - `('Pardubice fotbal', 0, 18)`
- **b) Finální stavy `RESEARCH` jobů**: `SUCCESS: 17`, `FAILED: 2`
- **c) `claims`**: `[]` (**0** claims)

## 3. `jobs.result_json` diagnostika (`identity_dropped_samples` & `drop_reasons`)
- **Job `8700427f-7e73-52d3-af8c-21af28fc6b6e` (`FAILED`)**:
  - Sportovní filtr vyřadil 9 nesportovních výsledků; identitní/relevanční filtr vyřadil 1 + 10 výsledků.
  - `identity_dropped_samples`: `I love Friday/Fridays. - WordReference Forums <https://forum.wordreference.com/threads/i-love-friday-fridays.4070095/>`, `Hoe kunnen we u helpen? | IND <https://ind.nl/nl>`, `My IND | IND <https://ind.nl/en/my-ind>`
- **Job `0cfe9cde-cb58-5736-b2f6-76c510fafc4c` (`FAILED`)**:
  - Prázdné raw výsledky pro `Pardubice ...` a `Mladá Boleslav fotbal`; identitní filtr vyřadil 10 výsledků.
  - `identity_dropped_samples`: `Emirates | Voyagez mieux <https://www.emirates.com/fr/french/?...>`, `Emirates | Fly Better <https://www.emirates.com/de/german/?...>`, `Emirates | Fly Better <https://www.emirates.com/?...>`
- **Job `a38bc029-9fec-558d-a7e6-4d7bd972ad5c` (`SUCCESS`)**:
  - Identitní filtr vyřadil 10 + 10 výsledků.
  - `identity_dropped_samples`: `Build Apps & Website services - Lowyat.NET <https://forum.lowyat.net/topic/5580378>`, `Why someone instantly see WhatsApp message? - Lowyat.NET <https://forum.lowyat.net/topic/5568207>`, `WhatsApp malware - Lowyat.NET <https://forum.lowyat.net/topic/5580272/+20>` (a v dalším dotazu `chaturbate.com`).

## 4. Nové `Fallback:` logy z běhu `20261208_180236_M745_1285` (commit `756908b`)
- `Fallback: task 1546 (domain TEAM_PROFILE_HOME) - vsechny planovane dotazy prazdne, zkousim 4 fallback dotazu`
- `Fallback: task 1546 - raw=0, vyrazeno filtry=0, pouzito=0, chybne dotazy=0`
- `Fallback: task 1549 (domain ABSENCES_HOME) - vsechny planovane dotazy prazdne, zkousim 4 fallback dotazu`
- `Fallback: task 1549 - raw=10, vyrazeno filtry=10, pouzito=0, chybne dotazy=0`
- `Fallback: task 1550 (domain ABSENCES_AWAY) - vsechny planovane dotazy prazdne, zkousim 4 fallback dotazu`
- `Fallback: task 1550 - raw=0, vyrazeno filtry=0, pouzito=0, chybne dotazy=0`
- `Fallback: task 1552 (domain EXPECTED_LINEUPS) - vsechny planovane dotazy prazdne, zkousim 4 fallback dotazu`
- `Fallback: task 1552 - raw=10, vyrazeno filtry=0, pouzito=0, chybne dotazy=0`
- `Fallback: task 1556 (domain MOTIVATION_HOME) - vsechny planovane dotazy prazdne, zkousim 4 fallback dotazu`
- `Fallback: task 1556 - raw=0, vyrazeno filtry=0, pouzito=0, chybne dotazy=0`
- `Fallback: task 1557 (domain MOTIVATION_AWAY) - vsechny planovane dotazy prazdne, zkousim 4 fallback dotazu`
