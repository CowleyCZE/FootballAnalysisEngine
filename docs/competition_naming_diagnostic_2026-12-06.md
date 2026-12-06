# Competition Naming Diagnostic Report — 2026-12-06 (TODO 26)

## 1. Stav DB (read-only)

Aktuální obsah tabulky `competitions` v `database/football.db` (`?mode=ro`):

| `id` | `name` | Počet zápasů (`matches`) | `MIN(scheduled_at)` | `MAX(scheduled_at)` |
|---:|---|---:|---|---|
| 1 | `Chance Liga` | 826 | `2018-07-20T12:00:00+00:00` | `2027-04-24T10:00:00+00:00` |
| 2 | `UEFA Conference League` | 6 | `2026-10-15T19:00:00+00:00` | `2026-12-17T20:00:00+00:00` |
| 3 | `Czech First League` | **0** | `NULL` | `NULL` |
| 4 | `UEFA Champions League` | 8 | `2026-09-10T19:00:00+00:00` | `2027-01-27T20:00:00+00:00` |
| 5 | `UEFA Europa League` | 16 | `2026-09-16T16:45:00+00:00` | `2027-01-28T20:00:00+00:00` |
| 6 | `MOL Cup` | 64 | `2026-07-25T08:30:00+00:00` | `2026-12-03T11:00:00+00:00` |

## 2. Tabulka `matches` — Slavia Praha (`team_id = 19`, sezona `2026-2027`)

| `competition_id` | Název soutěže | Počet zápasů | `MIN(scheduled_at)` | `MAX(scheduled_at)` |
|---:|---|---:|---|---|
| 1 | `Chance Liga` | 30 | `2026-07-26T13:00:00+00:00` | `2027-04-24T10:00:00+00:00` |
| 4 | `UEFA Champions League` | 8 | `2026-09-10T19:00:00+00:00` | `2027-01-27T20:00:00+00:00` |
| 6 | `MOL Cup` | 2 | `2026-09-16T14:00:00+00:00` | `2026-10-27T18:00:00+00:00` |

**Vysvětlení rozdílu mezi `pre_cleanup` a `post_cleanup`:**
- V `docs/history_audit_report_pre_cleanup.json` figurovala u `team_id=19` kombinace `1,3,4,6`.
- Při čištění duplicit v TODO 24 byl smazán duplicitní záznam `match_id = 677` (`Slavia Praha` vs `FK Mlada Boleslav`, `2026-10-24T16:00:00+00:00`, duplikát `match_id = 4` v `Chance Liga`), který byl **jediným** zápasem s `competition_id = 3`.
- V `docs/history_audit_report_post_cleanup.json` má proto `team_id=19` už jen legitimní soutěže `1,4,6`.

## 3. Analýza `competition_id = 3` (`Czech First League`) a původ dat

- Aktuální počet zápasů s `competition_id = 3`: **`0`** (žádné týmy, žádné datumy).
- Grep v kódu (`app/`, `scripts/`, `config/`) na `"Czech First League"` vrátil **0 výskytů**.

## 4. Dopad sloučení `3 -> 1`

- Počet ovlivněných zápasů: **`0`** (žádné přepočty formy ani statistik nejsou potřeba).
- Žádné konfigurační soubory ani importní skripty na `"Czech First League"` neodkazují.

## 5. Doporučení (bez zásahu do DB)

- **Není nutné nic slučovat ani přepočítávat**, protože `competition_id = 3` už nemá žádné navázané zápasy.
- Vlastník může podle uvážení buď řádek `competitions.id = 3` ponechat jako prázdný historický záznam, nebo jej odstranit (`DELETE FROM competitions WHERE id = 3;`).

## 6. Použité SQL dotazy (read-only `?mode=ro`)

```sql
SELECT id, name FROM competitions ORDER BY id;

SELECT c.id AS competition_id, c.name,
       COUNT(m.id) AS match_count,
       MIN(m.scheduled_at) AS min_date,
       MAX(m.scheduled_at) AS max_date
FROM competitions c
LEFT JOIN matches m ON m.competition_id = c.id
GROUP BY c.id, c.name
ORDER BY c.id;

SELECT m.competition_id, c.name, COUNT(*) AS cnt,
       MIN(m.scheduled_at) AS min_dt, MAX(m.scheduled_at) AS max_dt
FROM matches m
JOIN competitions c ON c.id = m.competition_id
WHERE (m.home_team_id = 19 OR m.away_team_id = 19) AND m.season = '2026-2027'
GROUP BY m.competition_id, c.name
ORDER BY m.competition_id;
```
