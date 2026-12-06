# History Cleanup Report — 2026-12-06 (TODO 24)

## 1. Záloha DB
- Vytvořena záloha `database/football.db.bak-20261206-172833` (není commitována).

## 2. Před/po stav duplicit (`history_audit`)

| Metrika | Před (`pre_cleanup`) | Po (`post_cleanup`) |
|---|---:|---:|
| `totals.matches` | 928 | 920 |
| `duplicate_pairs_same_kickoff` | 4 | **0** |
| `duplicate_pairs_same_day` | 4 | **0** |
| `team_season_multiple_competitions` | 9 | 9 (vysvětleno níže) |

Reporty:
- [history_audit_report_pre_cleanup.json](file:///home/cowley/FootballAnalysisEngine/docs/history_audit_report_pre_cleanup.json)
- [history_audit_report_post_cleanup.json](file:///home/cowley/FootballAnalysisEngine/docs/history_audit_report_post_cleanup.json)

## 3. Vyčištěné duplicitní páry (4 skupiny, 8 smazaných zápasů)

Pro každou skupinu byl ponechán nejstarší záznam s `kickoff_time_known=1`, `status=RESOLVED` a kompletní `match_statistics` (`xG` i `shots_on_target`). Všechny cizí klíče z duplicitních záznamů byly nejprve přeneseny na ponechaný `match_id` v jedné transakci na skupinu:

1. **Skupina `2026-10-31T14:00:00+00:00` (`home_team_id=216`, `away_team_id=5`):**
   - **Ponecháno:** `match_id = 705` (`kickoff_time_known=1`, `xG 3.02:1.50`, `OTS 12:4`).
   - **Smazáno:** `943, 944, 975` (3 zápasy).
   - **Přeneseno na `705`:** `claims=1191`, `statistical_snapshots=48`, `match_context_snapshots=3`, `match_predictions=3`, `research_tasks=42`.
2. **Skupina `2026-11-07T14:00:00+00:00` (`home_team_id=217`, `away_team_id=216`):**
   - **Ponecháno:** `match_id = 714` (`kickoff_time_known=1`, `xG 0.37:1.84`, `OTS 1:5`).
   - **Smazáno:** `947, 976, 980` (3 zápasy).
   - **Přeneseno na `714`:** `claims=9161`, `statistical_snapshots=336`, `match_context_snapshots=19`, `match_predictions=21`, `research_tasks=304`.
3. **Skupina `2026-11-04T17:00:00+00:00` (`home_team_id=17`, `away_team_id=8`):**
   - **Ponecháno:** `match_id = 712` (`kickoff_time_known=1`, `xG 0.68:1.26`, `OTS 3:7`).
   - **Smazáno:** `979` (1 zápas).
   - **Přeneseno na `712`:** `claims=1098`, `statistical_snapshots=80`, `match_context_snapshots=5`, `match_predictions=5`, `research_tasks=74`.
4. **Skupina `2026-10-24T16:00:00+00:00` (`home_team_id=19`, `away_team_id=12`):**
   - **Ponecháno:** `match_id = 4` (`kickoff_time_known=1`, `xG 2.88:1.42`, `OTS 7:2`).
   - **Smazáno:** `677` (1 zápas + 1 duplicitní řádek `match_statistics` bez `shots_on_target`).

**Celkem:** smazáno `8` duplicitních řádků v `matches` a `1` řádek v `match_statistics`; přeneseno `11 450` `claims`, `464` `statistical_snapshots`, `27` `match_context_snapshots`, `29` `match_predictions` a `420` `research_tasks`.

## 4. Ověření 9 případů `team_season_multiple_competitions` (`2026-2027`)

Soutěže nebyly přejmenovávány. Z 9 případů je **8 čistě legitimních** (domácí liga + pohár / evropské poháry) a **1 obsahuje nekonzistentní pojmenování téže ligy**:

| `team_id` | Tým | Soutěže v DB | Vyhodnocení |
|---:|---|---|---|
| 1 | AC Sparta Praha | `1:Chance Liga`, `5:UEFA Europa League`, `6:MOL Cup` | Legitimní (liga + EL + domácí pohár) |
| 3 | FC Slovan Liberec | `1:Chance Liga`, `6:MOL Cup` | Legitimní (liga + domácí pohár) |
| 6 | FC Viktoria Plzen | `1:Chance Liga`, `5:UEFA Europa League` | Legitimní (liga + EL) |
| 12 | FK Mlada Boleslav | `1:Chance Liga`, `6:MOL Cup` | Legitimní (liga + domácí pohár) |
| 17 | SK Artis Brno | `1:Chance Liga`, `6:MOL Cup` | Legitimní (liga + domácí pohár) |
| 18 | Jablonec | `1:Chance Liga`, `2:UEFA Conference League` | Legitimní (liga + EKL) |
| 19 | Slavia Praha | `1:Chance Liga`, `3:Czech First League`, `4:UEFA Champions League`, `6:MOL Cup` | **Nekonzistentní název ligy** (`Chance Liga` vs `Czech First League` pro tutéž soutěž) + legitimní LM a MOL Cup |
| 216 | Slovácko | `1:Chance Liga`, `6:MOL Cup` | Legitimní (liga + domácí pohár) |
| 217 | Zlín | `1:Chance Liga`, `6:MOL Cup` | Legitimní (liga + domácí pohár) |
