# History Audit Summary — 2026-12-06

## 1. Celkový audit (`database/football.db`, read-only)
- **Výstup:** `docs/history_audit_report.json`
- **Celkové počty:** `matches = 928`, `history_rows = 795`, `teams = 212`, `aliases = 215`
- **`clean`:** `false`
- **Nalezené problémy (`issue_counts`):**
  - `duplicates.duplicate_pairs_same_kickoff`: `4`
  - `duplicates.duplicate_pairs_same_day`: `4`
  - `competitions.team_season_multiple_competitions`: `9`
- **Bez problémů (`0`):** `home_equals_away`, `missing_team_rows`, `negative_goals`, `orphaned_statistics`, `missing_competition`, `null_or_unparseable_kickoff`, `naive_kickoff_time`, `alias_points_to_multiple_teams`.

## 2. Důkaz bez leakage pro zápas `#741` (17. kolo)
- **Zápas:** `#741` (`AC Sparta Praha` vs `FK Mlada Boleslav`, `cutoff = 2026-12-05T17:00:00+00:00`)
- **Výstup:** `docs/history_audit_match_741.json`
- **`cutoff_clean`:** `true` (žádný leakage z budoucnosti).

## 3. Doporučení k importu (bez zásahu do produkční DB)
1. **Deduplikace při importu:** Zkontrolovat a sloučit 4 duplicitní páry se stejným výkopem/dnem (pravděpodobně rozdílné aliasy nebo duplicitní importy ze dvou zdrojů).
2. **Více soutěží v jedné sezóně (`team_season_multiple_competitions = 9`):** Ověřit, zda jde o legitimní účast v domácí lize + evropských pohárech, nebo o nekonzistentní pojmenování soutěže při importu.
