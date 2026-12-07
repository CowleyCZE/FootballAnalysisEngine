# -*- coding: utf-8 -*-

import json
import os
import sqlite3
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from typing import List, Any, Optional

from app.database.config import get_db_path


def _load_local_env() -> None:
    """Load simple KEY=VALUE settings without requiring python-dotenv.

    Volá se až z `main()` (TODO 6.1) – import modulu nesmí měnit `os.environ`.
    """
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, encoding="utf-8") as env_file:
        for raw_line in env_file:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None  # type: ignore
    sys.exit("Je vyžadován Python 3.9+ (zoneinfo).")

from app.orchestrator.orchestrator import MasterOrchestrator
from app.database.match_cleanup import delete_matches_cascade

DB_PATH = get_db_path()
DEFAULT_TZ = "Europe/Prague"


# ---------------------------------------------------------------------------
# Pomocné funkce
# ---------------------------------------------------------------------------

def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def input_required(prompt: str) -> str:
    while True:
        value = input(prompt).strip()
        if value:
            return value
        print("  ! Hodnota nesmí být prázdná, zkuste to znovu.")


def parse_datetime(text: str, tz_name: str) -> datetime:
    """Parsuje 'DD.MM.YYYY HH:MM' nebo 'YYYY-MM-DD HH:MM' a převádí na UTC."""
    text = text.strip()
    dt = None
    for fmt in ("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M",
                "%d.%m.%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%d.%m.%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue

    if dt is None:
        raise ValueError("Neplatný formát data a času (očekáváno DD.MM.YYYY HH:MM nebo YYYY-MM-DD HH:MM).")

    try:
        tz = ZoneInfo(tz_name)
    except Exception as e:
        raise ValueError(f"Neplatné časové pásmo '{tz_name}': {e}")
    return dt.replace(tzinfo=tz).astimezone(timezone.utc)


def normalize_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def get_or_create_team(cursor: sqlite3.Cursor, name: str) -> int:
    """TODO 11.28: jednotná identita týmů (aliasy, kanonický klíč). Dřívější vlastní varianta zakládala duplicity
    („Zlín“ vedle „FC FASTAV Zlin“), takže zápas neměl historii ani xG."""
    from app.database.team_identity import get_or_create_team as canonical_get_or_create_team
    return canonical_get_or_create_team(cursor.connection, name)


def get_or_create_competition(cursor: sqlite3.Cursor, name: str) -> int:
    norm = normalize_name(name)
    # SQLite's built-in lower() is ASCII-only, so it does not reliably match
    # Czech names containing uppercase accented characters (for example Č).
    rows = cursor.execute("SELECT id, name FROM competitions").fetchall()
    for row in rows:
        if normalize_name(row["name"]) == norm:
            return int(row["id"])

    # Ignore a concurrent insert racing between the lookup and insert, then
    # resolve the canonical row using the same Unicode-aware normalization.
    cursor.execute("INSERT OR IGNORE INTO competitions (name) VALUES (?)", (name.strip(),))
    if cursor.rowcount:
        return int(cursor.lastrowid)
    rows = cursor.execute("SELECT id, name FROM competitions").fetchall()
    for row in rows:
        if normalize_name(row["name"]) == norm:
            return int(row["id"])
    raise sqlite3.IntegrityError(f"Soutěž '{name}' již existuje, ale nelze ji načíst.")


def list_matches() -> List[sqlite3.Row]:
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT m.id, m.status, m.scheduled_at, m.competition,
                   th.name AS home_team, ta.name AS away_team
            FROM matches m
            LEFT JOIN teams th ON m.home_team_id = th.id
            LEFT JOIN teams ta ON m.away_team_id = ta.id
            ORDER BY m.scheduled_at, m.id
        """).fetchall()
    finally:
        conn.close()
    return rows


def print_matches(rows: List[sqlite3.Row]) -> None:
    if not rows:
        print("\n  (Žádné zápasy v databázi.)")
        return
    print(f"\n  {'ID':<5} {'Domácí':<22} {'Hostující':<22} {'Soutěž':<20} {'Datum a čas':<20} {'Stav':<10}")
    print("  " + "-" * 100)
    for r in rows:
        # SQLite allows nullable legacy values, and LEFT JOIN can produce a
        # missing team name.  Convert to strings before applying width specs:
        # formatting None with '<22' raises TypeError in Python.
        values = (
            r["id"],
            r["home_team"] or "?",
            r["away_team"] or "?",
            r["competition"] or "?",
            r["scheduled_at"] or "?",
            r["status"] or "?",
        )
        match_id, home, away, competition, scheduled_at, status = values
        print(f"  {match_id:<5} {home:<22} {away:<22} "
              f"{competition:<20} {scheduled_at:<20} {status:<10}")


def list_all_pipeline_runs() -> List[sqlite3.Row]:
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT p.run_id, p.match_id, p.state, p.cycle, p.max_cycles,
                   p.started_at, p.updated_at, p.finished_at, p.error_text,
                   th.name AS home_team, ta.name AS away_team,
                   m.competition, m.scheduled_at
            FROM pipeline_runs p
            JOIN matches m ON p.match_id = m.id
            LEFT JOIN teams th ON m.home_team_id = th.id
            LEFT JOIN teams ta ON m.away_team_id = ta.id
            ORDER BY p.started_at DESC, p.id DESC
        """).fetchall()
    finally:
        conn.close()
    return rows


def matches_with_runs() -> List[sqlite3.Row]:
    return list_all_pipeline_runs()


def select_match(prompt: str = "Zadejte ID zápasu: ") -> Optional[int]:
    raw = input(prompt).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        print("  ! Neplatné ID (očekáváno celé číslo).")
        return None


def select_run(prompt: str = "Vyberte běh (číslo, Run ID nebo ID zápasu): ",
               runs: Optional[List[sqlite3.Row]] = None) -> Optional[sqlite3.Row]:
    if runs is None:
        runs = list_all_pipeline_runs()
    if not runs:
        print("  (Žádný zápas nemá spuštěnou analýzu.)")
        return None

    raw = input(prompt).strip()
    if not raw:
        return None

    # 1. Přímá shoda podle run_id
    for r in runs:
        if r["run_id"] == raw:
            return r

    # 2. Přímá shoda podle pořadového čísla v seznamu (1..N)
    if raw.isdigit():
        val = int(raw)
        if 1 <= val <= len(runs):
            return runs[val - 1]

    # 3. Pokud bylo zadáno ID zápasu
    if raw.isdigit():
        match_id = int(raw)
        match_runs = [r for r in runs if r["match_id"] == match_id]
        if match_runs:
            if len(match_runs) == 1:
                return match_runs[0]
            print(f"\n  Pro zápas #{match_id} existuje {len(match_runs)} běhů:")
            for idx, r in enumerate(match_runs, 1):
                label = f"{r['home_team'] or '?'} vs {r['away_team'] or '?'}"
                st = r['started_at'][:19] if r['started_at'] else '?'
                print(f"    [{idx}] Run ID: {r['run_id']} | Stav: {r['state']} | Start: {st}")
            sub = input(f"  Vyberte konkrétní běh [1-{len(match_runs)}, Enter=nejnovější]: ").strip()
            if not sub:
                return match_runs[0]
            if sub.isdigit() and 1 <= int(sub) <= len(match_runs):
                return match_runs[int(sub) - 1]

    print("  ! Neplatná volba běhu.")
    return None


# ---------------------------------------------------------------------------
# 1. Přidat nový zápas
# ---------------------------------------------------------------------------

def add_match() -> None:
    print("\n=== Přidat nový zápas ===")
    home = input_required("Domácí tým (např. 'Sparta Praha'): ")
    away = input_required("Hostující tým (např. 'Slavia Praha'): ")
    while True:
        competition = input_required("Název soutěže (např. 'Chance Liga'): ")
        if any(ch.isdigit() for ch in competition) and sum(ch.isdigit() for ch in competition) >= 4 and (":" in competition or "." in competition or "-" in competition):
            print("  ! Vypadá to jako datum, ne název soutěže. Zadejte např. 'Chance Liga'.")
            continue
        break
    datetime_text = input_required("Datum a čas zápasu (DD.MM.YYYY HH:MM nebo YYYY-MM-DD HH:MM): ")
    tz_name = input(f"Časové pásmo [{DEFAULT_TZ}]: ").strip() or DEFAULT_TZ

    try:
        kickoff_utc = parse_datetime(datetime_text, tz_name)
    except ValueError as e:
        print(f"  ! {e}")
        return

    conn = get_connection()
    try:
        cursor = conn.cursor()
        home_id = get_or_create_team(cursor, home)
        away_id = get_or_create_team(cursor, away)
        if home_id == away_id:
            conn.rollback()
            print("  ! Domácí a hostující tým je stejný – zápas nelze uložit.")
            return
        comp_id = get_or_create_competition(cursor, competition)

        cursor.execute("""
            INSERT INTO matches (home_team_id, away_team_id, competition_id, competition, scheduled_at, status)
            VALUES (?, ?, ?, ?, ?, 'RESOLVED')
        """, (home_id, away_id, comp_id, competition, kickoff_utc.isoformat()))
        match_id = int(cursor.lastrowid)
        conn.commit()
        print(f"\n  ✔ Zápas #{match_id} uložen: "
              f"{home} vs {away} ({competition}), {kickoff_utc.strftime('%Y-%m-%d %H:%M UTC')}")
        _print_worker_status(conn)
        answer = input("  Spustit analýzu hned? [Y/n]: ").strip().lower()
        if answer in ("n", "no", "ne"):
            print("  Analýza nespuněna – zápas lze spustit později z menu (volba 6).")
            return
        print("  Spouštím analýzu.")
        cutoff_utc = datetime.now(timezone.utc)
        try:
            orchestrator = MasterOrchestrator(db_path=DB_PATH)
            run_id = orchestrator.start_pipeline(
                match_id,
                data_cutoff_at=cutoff_utc,
            )
            print(f"  ✔ Analýza spuštěna. Run ID: {run_id}")
        except Exception as e:
            print(f"  ! Zápas je uložen, ale analýzu se nepodařilo spustit: {e}")
    except sqlite3.Error as e:
        conn.rollback()
        print(f"  ! Chyba při ukládání do databáze: {e}")
    finally:
        conn.close()


def add_team() -> None:
    """Register a team and queue a standalone, reusable profile research job."""
    print("\n=== Přidat tým ===")
    name = input_required("Název týmu: ")
    conn = get_connection()
    try:
        team_id = get_or_create_team(conn.cursor(), name)
        conn.commit()
    except sqlite3.Error as exc:
        conn.rollback()
        print(f"  ! Tým se nepodařilo uložit: {exc}")
        return
    finally:
        conn.close()
    try:
        run_id, _job_id = MasterOrchestrator(db_path=DB_PATH).start_team_profile_research(team_id)
        print(f"  ✔ Tým #{team_id} uložen: {name}")
        print(f"  ✔ Vyhledávání týmového profilu zařazeno do fronty. Run ID: {run_id}")
        print("  Profil se uloží po zpracování úlohy výzkumným workerem.")
    except Exception as exc:
        print(f"  ! Tým je uložen, ale vyhledávání se nepodařilo zařadit: {exc}")


# ---------------------------------------------------------------------------
# 2. Spustit analýzu
# ---------------------------------------------------------------------------

def _print_worker_status(conn: sqlite3.Connection) -> None:
    """Krátký stavový řádek: aktivní workery a čekající joby ve frontě (TODO audit bod 17)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    workers = conn.execute(
        "SELECT COUNT(*) FROM workers WHERE status IN ('IDLE', 'BUSY') AND last_heartbeat >= ?",
        (cutoff,),
    ).fetchone()[0]
    queued = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status IN ('PENDING', 'RETRY')"
    ).fetchone()[0]
    print(f"  Stav: aktivní workery: {workers} | čekající joby: {queued}")
    if workers == 0:
        print("  ! Žádný aktivní worker – spusťte scripts/run_worker.py, jinak analýza počká ve frontě.")


def run_analysis() -> None:
    print("\n=== Spustit analýzu ===")
    rows = list_matches()
    print_matches(rows)
    if not rows:
        return
    match_id = select_match("Vyberte zápas podle ID: ")
    if match_id is None:
        return

    cutoff_text = input(
        "Data cutoff (DD.MM.YYYY HH:MM nebo YYYY-MM-DD HH:MM; Enter = aktuální čas UTC): "
    ).strip()
    if cutoff_text:
        tz_name = input(f"Časové pásmo cutoffu [{DEFAULT_TZ}]: ").strip() or DEFAULT_TZ
        try:
            cutoff_utc = parse_datetime(cutoff_text, tz_name)
        except ValueError as e:
            print(f"  ! {e}")
            return
    else:
        cutoff_utc = datetime.now(timezone.utc)

    conn = get_connection()
    try:
        _print_worker_status(conn)
    finally:
        conn.close()
    try:
        orchestrator = MasterOrchestrator(db_path=DB_PATH)
        run_id = orchestrator.start_pipeline(
            match_id,
            data_cutoff_at=cutoff_utc,
        )
        print(f"\n  ✔ Pipeline spuštěna přes MasterOrchestrator.")
        print(f"    Run ID: {run_id}")
        print("    Stav analýzy sledujete volbou 5 (Kontrola stavu analýzy).")
    except ValueError as e:
        print(f"  ! {e}")
    except Exception as e:
        print(f"  ! Nepodařilo se spustit pipeline: {e}")
        print("    Zkontrolujte, zda běží worker (scripts/run_worker.py), a zkuste akci opakovat.")


# ---------------------------------------------------------------------------
# 3. Zápasy s analýzou
# ---------------------------------------------------------------------------

def show_matches_with_analysis() -> None:
    print("\n=== Zápasy s analýzou ===")
    runs = list_all_pipeline_runs()
    if not runs:
        print("  (Žádný zápas nemá spuštěnou analýzu.)")
        return
    print(f"\n  {'#':<4} {'Match ID':<9} {'Zápas':<42} {'Run ID':<30} {'Stav pipeline':<14} {'Cyklus':<8}")
    print("  " + "-" * 115)
    for idx, r in enumerate(runs, 1):
        label = f"{r['home_team'] or '?'} vs {r['away_team'] or '?'}"
        print(f"  {idx:<4} #{r['match_id']:<8} {label:<42} {r['run_id']:<30} {r['state']:<14} {r['cycle']}/{r['max_cycles']:<6}")


# ---------------------------------------------------------------------------
# 4. Výsledky analýzy
# ---------------------------------------------------------------------------
def _print_analysis_block(title: str, payload: Any, max_chars: int = 4000) -> None:
    """Vypíše položky analýzy jako přehledné odrážky se zalamováním (místo surového json.dumps)."""
    print(f"  {title}:")
    if isinstance(payload, dict):
        entries = list(payload.items())
    elif isinstance(payload, (list, tuple)):
        entries = [("", item) for item in payload]
    else:
        entries = [("", payload)]
    printed = 0
    for key, value in entries:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
        text = " ".join(str(text).split())
        label = f"{key}: " if key else ""
        bullet = textwrap.fill(f"{label}{text}", width=100,
                               initial_indent="    - ", subsequent_indent="      ")
        if printed + len(bullet) > max_chars:
            print("    … (výpis zkrácen)")
            break
        print(bullet)
        printed += len(bullet)


def show_analysis_results() -> None:
    print("\n=== Výsledky analýzy ===")
    runs = list_all_pipeline_runs()
    if not runs:
        print("  (Žádný zápas nemá spuštěnou analýzu.)")
        return
    print(f"\n  {'#':<4} {'Match ID':<9} {'Zápas':<42} {'Run ID':<30} {'Stav':<13}")
    print("  " + "-" * 105)
    for idx, r in enumerate(runs, 1):
        label = f"{r['home_team'] or '?'} vs {r['away_team'] or '?'}"
        print(f"  {idx:<4} #{r['match_id']:<8} {label:<42} {r['run_id']:<30} {r['state']:<13}")

    pipeline = select_run("Vyberte běh (číslo #, Run ID nebo Match ID): ", runs=runs)
    if not pipeline:
        return

    conn = get_connection()
    try:
        run_id = pipeline["run_id"]
        match_id = pipeline["match_id"]

        print("\n  --- Základní info ---")
        print(f"  Zápas:      {pipeline['home_team']} vs {pipeline['away_team']}")
        print(f"  Soutěž:     {pipeline['competition'] or '?'}")
        print(f"  Datum:      {pipeline['scheduled_at'] or '?'}")
        print(f"  Run ID:     {run_id}")
        print(f"  Stav runu:  {pipeline['state']}")

        # Produkční AIWorker ukládá výsledek do jobs.result_json, ne do ai_runs.
        ai = conn.execute(
            "SELECT status, result_json, error_text FROM jobs "
            "WHERE run_id = ? AND job_type = 'AI_ANALYSIS' ORDER BY id DESC LIMIT 1",
            (run_id,),
        ).fetchone() if run_id else None
        print("\n  --- AI Analýza ---")
        if ai:
            print(f"  Stav jobu: {ai['status']}")
            raw = ai["result_json"]
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        print(f"  Stav analýzy: {parsed.get('status', '?')}")
                        conclusion = parsed.get("conclusion") or parsed.get("summary")
                        if conclusion:
                            print(f"  Závěr: {conclusion}")
                        teams_analysis = parsed.get("teams") or parsed.get("team_analysis")
                        if teams_analysis:
                            _print_analysis_block("Analýza týmů", teams_analysis)
                        key_factors = parsed.get("key_factors")
                        if key_factors:
                            _print_analysis_block("Klíčové faktory", key_factors)
                        if not conclusion and not teams_analysis and not key_factors:
                            print(f"  Odpověď: {json.dumps(parsed, ensure_ascii=False)[:2000]}")
                    else:
                        print(f"  Odpověď: {json.dumps(parsed, ensure_ascii=False)[:2000]}")
                except (ValueError, TypeError):
                    print(f"  Odpověď: {str(raw)[:2000]}")
            elif ai["error_text"]:
                print(f"  Chyba: {ai['error_text']}")
            else:
                print("  Job zatím neobsahuje výsledek.")
        else:
            st = pipeline["state"] if pipeline else "N/A"
            err = pipeline["error_text"] if pipeline and pipeline["error_text"] else ""
            if st in ("UNRESOLVED", "FAILED", "CANCELLED"):
                reason = f" ({err})" if err else ""
                print(f"  AI analýza nebyla vytvořena — pipeline skončila ve stavu '{st}'{reason}.")
            else:
                print(f"  AI analýza nebyla vytvořena (aktuální stav pipeline: {st}).")

        # Audit
        audit = conn.execute(
            "SELECT status, result_json, error_text FROM jobs "
            "WHERE run_id = ? AND job_type = 'AUDIT' ORDER BY id DESC LIMIT 1",
            (run_id,),
        ).fetchone() if run_id else None
        print("\n  --- Audit ---")
        if audit:
            print(f"  Stav jobu: {audit['status']}")
            if audit["result_json"]:
                try:
                    audit_result = json.loads(audit["result_json"])
                    print(f"  Výsledek auditu: {audit_result.get('status', '?')}  |  "
                          f"Skóre: {audit_result.get('audit_score', '?')}")
                    for issue in audit_result.get("issues", [])[:20]:
                        print(f"    [{issue.get('severity', '?')}] {issue.get('type', '')}: "
                              f"{issue.get('description', '')}")
                except (ValueError, TypeError):
                    print(f"  Nečitelný výsledek auditu: {str(audit['result_json'])[:1000]}")
            elif audit["error_text"]:
                print(f"  Chyba: {audit['error_text']}")
            else:
                print("  Job zatím neobsahuje výsledek.")
        else:
            st = pipeline["state"] if pipeline else "N/A"
            err = pipeline["error_text"] if pipeline and pipeline["error_text"] else ""
            if st in ("UNRESOLVED", "FAILED", "CANCELLED"):
                reason = f" ({err})" if err else ""
                print(f"  Audit nebyl vytvořen — pipeline skončila ve stavu '{st}'{reason}.")
            else:
                print(f"  Audit nebyl vytvořen (aktuální stav pipeline: {st}).")

        # Diagnostika vyhledávání / Research
        research_jobs = conn.execute(
            "SELECT job_id, payload_json, result_json, error_text FROM jobs "
            "WHERE run_id = ? AND job_type = 'RESEARCH' ORDER BY id",
            (run_id,),
        ).fetchall() if run_id else []
        print("\n  --- Diagnostika vyhledávání (Research) ---")
        if research_jobs:
            for rj in research_jobs:
                domain_str = "?"
                if rj["payload_json"]:
                    try:
                        p = json.loads(rj["payload_json"])
                        domain_str = p.get("domain", "?")
                    except Exception:
                        pass
                print(f"  Doména {domain_str}:")
                if rj["result_json"]:
                    try:
                        res_dict = json.loads(rj["result_json"])
                        warns = res_dict.get("warnings", []) if isinstance(res_dict, dict) else []
                        if warns:
                            for w in warns:
                                print(f"    ! {w}")
                        else:
                            st = res_dict.get("status", "SUCCESS")
                            print(f"    ✔ Výzkum dokončen se stavem '{st}' (důkazů: {res_dict.get('evidence_count', 0)}, zdrojů: {res_dict.get('sources_count', 0)}).")
                    except Exception:
                        print(f"    ! {str(rj['result_json'])[:200]}")
                elif rj["error_text"]:
                    print(f"    ! Chyba: {rj['error_text']}")
                else:
                    print("    (Čeká na zpracování nebo probíhá.)")
        else:
            print("  (Žádné výzkumné joby.)")

        # Claims
        run_db = conn.execute("SELECT id FROM runs WHERE run_id = ?", (run_id,)).fetchone() if run_id else None
        claims = conn.execute(
            "SELECT claim_text, status, confidence FROM claims WHERE run_id = ? ORDER BY id DESC LIMIT 30",
            (run_db["id"],),
        ).fetchall() if run_db else []
        print("\n  --- Claims ---")
        if claims:
            for c in claims:
                conf = f"{c['confidence']:.2f}" if c["confidence"] is not None else "?"
                print(f"    [{c['status']}] (důvěryhodnost {conf}) {c['claim_text'][:120]}")
        else:
            print("  (Žádná tvrzení.)")

        # Statistiky a snapshoty
        prediction = conn.execute(
            "SELECT * FROM match_predictions WHERE run_id = ?", (run_id,)
        ).fetchone() if run_id else None
        print("\n  --- Pravděpodobnostní tip přesného skóre ---")
        if prediction:
            print(f"  Tip skóre (nejpravděpodobnější výsledek 1X2): {prediction['predicted_home_goals']}:{prediction['predicted_away_goals']}")
            print(f"  Očekávané góly: domácí {prediction['expected_home_goals']:.2f} | hosté {prediction['expected_away_goals']:.2f}")
            print(f"  Pravděpodobnosti 1-X-2: {prediction['home_win_probability']:.1%} / {prediction['draw_probability']:.1%} / {prediction['away_win_probability']:.1%}")
            print(f"  Historické zápasy ve vzorku: {prediction['sample_size']} | model {prediction['model_version']}")
            factors = json.loads(prediction["factors_json"]) if "factors_json" in prediction.keys() and prediction["factors_json"] else {}
            if isinstance(factors, dict) and factors.get("modal_score"):
                modal_prob = factors.get("modal_score_probability")
                modal_text = factors["modal_score"].replace("-", ":")
                if modal_prob is not None:
                    modal_text += f" ({modal_prob:.1%})"
                print(f"  Nejpravděpodobnější přesné skóre: {modal_text}")
            scores = json.loads(prediction["score_probabilities_json"] or "{}")
            if scores:
                top3 = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:3]
                print("  Top-3 skóre: " + ", ".join(f"{score.replace('-', ':')} ({prob:.1%})" for score, prob in top3))
            if factors.get("prior_only"):
                print("  ! Pouze prior: pro alespoň jeden tým chybí historie, tip má nízkou důvěru.")
        else:
            print("  Zatím nelze vypočítat: chybí použitelná historie skóre obou týmů před cutoffem.")

        # Statistiky a snapshoty
        print("\n  --- Statistiky ---")
        run_db = conn.execute("SELECT id FROM runs WHERE run_id = ?", (run_id,)).fetchone() if run_id else None
        snapshots = conn.execute(
            "SELECT s.*, t.name as team_name "
            "FROM statistical_snapshots s "
            "LEFT JOIN teams t ON s.team_id = t.id "
            "WHERE s.run_id = ? "
            "ORDER BY s.id",
            (run_db["id"],),
        ).fetchall() if run_db else []

        if snapshots:
            print(f"  {'Tým':<20} {'Metrika':<15} {'Hodnota':<10} {'Sample':<8} {'xG cov.':<10} {'Cutoff':<20}")
            print("  " + "-" * 85)
            unsupported_seen = False
            for snap in snapshots:
                from app.statistics.team_features import metric_availability, UNSUPPORTED_BY_FEED_LABEL
                tname = snap["team_name"] or "Zápas/Celkem"
                if metric_availability(snap["metric"], snap["value"], snap["sample_size"]):
                    val = "nepodpor."
                    unsupported_seen = True
                else:
                    val = f"{snap['value']:.2f}" if snap["value"] is not None else "N/A"
                cov = f"{snap['coverage'] * 100:.0f}%" if snap["coverage"] is not None else "?"
                cutoff_val = snap["data_cutoff_at"][:19] if snap["data_cutoff_at"] else "?"
                print(f"  {tname:<20} {snap['metric']:<15} {val:<10} {snap['sample_size']:<8} {cov:<10} {cutoff_val:<20}")
            if unsupported_seen:
                print(f"  * nepodpor. = {UNSUPPORTED_BY_FEED_LABEL} (zdroj neobsahuje střelecké souřadnice/penalty/game-state data).")
        else:
            stats = conn.execute(
                "SELECT * FROM match_statistics WHERE match_id = ?", (match_id,)
            ).fetchone()
            if stats:
                keys = ["home_goals", "away_goals", "home_shots", "away_shots",
                        "home_shots_on_target", "away_shots_on_target",
                        "home_possession", "away_possession", "home_corners", "away_corners",
                        "home_yellow_cards", "away_yellow_cards", "home_red_cards", "away_red_cards",
                        "home_xg", "away_xg"]
                for k in keys:
                    if stats[k] is not None:
                        print(f"    {k}: {stats[k]}")
            else:
                print("  (Žádné statistické snapshoty pro tento run.)")

        stats_job = conn.execute(
            "SELECT result_json, error_text FROM jobs WHERE run_id = ? AND job_type = 'STATISTICS' ORDER BY id DESC LIMIT 1",
            (run_id,),
        ).fetchone() if run_id else None
        if stats_job:
            if stats_job["result_json"]:
                try:
                    res_dict = json.loads(stats_job["result_json"])
                    warns = res_dict.get("warnings", []) if isinstance(res_dict, dict) else []
                    if warns:
                        print("\n  Varování statistik:")
                        for w in warns:
                            print(f"    ! {w}")
                except Exception:
                    pass
            elif stats_job["error_text"]:
                print(f"\n  Chyba výpočtu statistik: {stats_job['error_text']}")

        # Stav pipeline
        print("\n  --- Stav pipeline ---")
        if pipeline:
            jobs = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM jobs WHERE run_id = ? GROUP BY status", (pipeline["run_id"],)
            ).fetchall()
            print(f"  Run ID: {pipeline['run_id']}  |  Stav: {pipeline['state']}  |  "
                  f"Cyklus: {pipeline['cycle']}/{pipeline['max_cycles']}")
            for j in jobs:
                print(f"    {j['status']}: {j['cnt']} jobů")
        else:
            print("  (Žádný pipeline run.)")

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. Stav analýzy
# ---------------------------------------------------------------------------

def check_analysis_status() -> None:
    print("\n=== Stav analýzy ===")
    runs = list_all_pipeline_runs()
    if not runs:
        print("  (Žádný zápas nemá spuštěnou analýzu.)")
        return
    print(f"\n  {'#':<4} {'Match ID':<9} {'Zápas':<42} {'Run ID':<30} {'Stav':<13}")
    print("  " + "-" * 105)
    for idx, r in enumerate(runs, 1):
        label = f"{r['home_team'] or '?'} vs {r['away_team'] or '?'}"
        print(f"  {idx:<4} #{r['match_id']:<8} {label:<42} {r['run_id']:<30} {r['state']:<13}")

    pipeline = select_run("Vyberte běh (číslo #, Run ID nebo Match ID): ", runs=runs)
    if not pipeline:
        return

    conn = get_connection()
    try:
        run_id = pipeline["run_id"]

        print(f"\n  Run ID: {run_id}")
        print(f"  Zápas:  {pipeline['home_team']} vs {pipeline['away_team']} (#{pipeline['match_id']})")
        print(f"  Stav:   {pipeline['state']}  |  Cyklus: {pipeline['cycle']}/{pipeline['max_cycles']}")
        print(f"  Start:  {pipeline['started_at']}  |  Poslední aktualizace: {pipeline['updated_at']}")
        if pipeline["finished_at"]:
            print(f"  Konec:  {pipeline['finished_at']}")
        if pipeline["error_text"]:
            print(f"  Důvod/Chyba: {pipeline['error_text']}")

        # Souhrn běhu s jmenovateli a rozpadem podle typu úlohy
        summary = MasterOrchestrator(db_path=DB_PATH).build_run_summary(run_id)
        print("\n  Souhrn běhu s jmenovateli (stav: %s):" % summary.get("state", "?"))
        if summary:
            counts = summary.get("counts", {})
            print(f"    Zápasů: 1  |  Běhů pro zápas: {counts.get('runs_for_match', 1)}  |  "
                  f"Jobů celkem: {counts.get('jobs', 0)}  |  Research úloh: {counts.get('research_tasks', 0)}")
            for job_type, bucket in (summary.get("jobs_by_type") or {}).items():
                statuses = ", ".join(f"{s} {c}" for s, c in sorted(bucket["statuses"].items()))
                print(f"    {job_type:<12} celkem {bucket['total']}: {statuses}")
            domains = summary.get("domains", {})
            print(f"    Povinné research domény: {domains.get('required_tasks_successful', 0)}/{domains.get('required_tasks', 0)} splněno "
                  f"(domén celkem {domains.get('total', 0)})")
            for domain, bucket in (domains.get("by_domain") or {}).items():
                statuses = ", ".join(f"{s} {c}" for s, c in sorted(bucket["statuses"].items()))
                print(f"      {domain:<18} úloh {bucket['total']} (povinných {bucket['required']}): {statuses}")
            not_ok = summary.get("required_jobs", {}).get("items", [])
            if not_ok:
                print("    Povinné joby bez SUCCESS:")
                for item in not_ok:
                    note = " (přijato – viz policy research)" if item.get("accepted") else ""
                    print(f"      {item['job_type']} → {item['status']} (pokusy {item['attempts']}){note}")
            reason_codes = summary.get("research_reason_codes", [])
            if reason_codes:
                print("    Research důvody (reason codes):")
                for rc in reason_codes:
                    retriable = "opakovatelný" if rc.get("retriable") else "neopakovatelný"
                    print(f"      {rc['reason_code']} ({retriable}, stav {rc.get('result_status') or '?'})")
            unresolved = summary.get("unresolved", {})
            if unresolved.get("is_unresolved"):
                print(f"    Běh UNRESOLVED – důvod: {unresolved.get('reason') or 'neuveden'}")
        else:
            print("    (Žádné joby.)")

        # Právě pracující worker(y)
        active = conn.execute(
            "SELECT job_id, job_type, worker_id, started_at FROM jobs WHERE run_id = ? AND status = 'CLAIMED'",
            (run_id,)
        ).fetchall()
        if active:
            print("\n  Aktivní worker(y):")
            for a in active:
                print(f"    Worker '{a['worker_id']}' zpracovává job {a['job_type']} ({(a['job_id'] or '')[:13]}… od {a['started_at'][:19]})")

        # Poslední chyba a plánovaný retry
        retry_job = conn.execute(
            "SELECT job_id, job_type, attempts, max_attempts, next_attempt_at, error_text FROM jobs "
            "WHERE run_id = ? AND status = 'RETRY' ORDER BY next_attempt_at ASC LIMIT 1",
            (run_id,)
        ).fetchone()
        if retry_job:
            print("\n  Plánované opakování (RETRY):")
            print(f"    Job: {retry_job['job_type']} ({(retry_job['job_id'] or '')[:13]}…), Pokus: {retry_job['attempts']}/{retry_job['max_attempts']}")
            if retry_job['next_attempt_at']:
                print(f"    Další pokus naplánován na: {retry_job['next_attempt_at']}")
            if retry_job['error_text']:
                print(f"    Poslední chyba: {retry_job['error_text']}")

        # Detailní přehled jobů
        detail = conn.execute(
            "SELECT job_id, job_type, status, worker_id, attempts, max_attempts, next_attempt_at, error_text "
            "FROM jobs WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        if detail:
            print("\n  Detail jobů:")
            for j in detail[:50]:
                w_info = f" worker: {j['worker_id']}" if j["worker_id"] else ""
                retry_info = f" next_retry: {j['next_attempt_at'][:19]}" if j["next_attempt_at"] else ""
                err_info = f"  ! Chyba: {j['error_text'][:80]}" if j["error_text"] else ""
                print(f"    [{j['status']:<8}] {j['job_type']:<12} (pokusy: {j['attempts']}/{j['max_attempts']}{w_info}{retry_info}){err_info}")

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 6. Všechny zápasy
# ---------------------------------------------------------------------------

def show_all_matches() -> None:
    print("\n=== Všechny zápasy ===")
    print_matches(list_matches())


# ---------------------------------------------------------------------------
# 7. Smazat zadané zápasy
# ---------------------------------------------------------------------------

def list_entered_matches() -> List[sqlite3.Row]:
    """Zápasy zadané uživatelem = zápasy bez uloženého výsledku (importovaná historie se nenabízí)."""
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT m.id, m.status, m.scheduled_at, m.competition,
                   th.name AS home_team, ta.name AS away_team
            FROM matches m
            LEFT JOIN teams th ON m.home_team_id = th.id
            LEFT JOIN teams ta ON m.away_team_id = ta.id
            WHERE NOT EXISTS (SELECT 1 FROM match_statistics s WHERE s.match_id = m.id
                              AND s.home_goals IS NOT NULL AND s.away_goals IS NOT NULL)
            ORDER BY m.scheduled_at, m.id
        """).fetchall()
    finally:
        conn.close()
    return rows


def delete_entered_matches() -> None:
    print("\n=== Smazat zadané zápasy ===")
    rows = list_entered_matches()
    print_matches(rows)
    if not rows:
        return
    available = {int(r["id"]) for r in rows}
    raw = input("ID zápasů ke smazání (oddělené čárkou), 'vse' = všechny uvedené, Enter = zpět: ").strip()
    if not raw:
        return
    if raw.lower() in {"vse", "vše", "all"}:
        selected = sorted(available)
    else:
        try:
            selected = sorted({int(p) for p in raw.replace(";", ",").replace(" ", ",").split(",") if p.strip()})
        except ValueError:
            print("  ! Neplatný vstup (očekávána čísla ID).")
            return
        unknown = [i for i in selected if i not in available]
        if unknown:
            print(f"  ! ID {', '.join(map(str, unknown))} nejsou mezi zadanými zápasy (zápasy s výsledkem se mazat nedají).")
            selected = [i for i in selected if i in available]
    if not selected:
        return
    answer = input(f"Opravdu trvale smazat {len(selected)} zápasů včetně jejich analýz? [ano/ne]: ").strip().lower()
    if answer not in {"ano", "a", "y", "yes"}:
        print("  Zrušeno, nic nebylo smazáno.")
        return
    conn = get_connection()
    try:
        deleted = delete_matches_cascade(conn, selected)
    except sqlite3.Error as e:
        print(f"  ! Mazání selhalo, změny vráceny: {e}")
        return
    finally:
        conn.close()
    print(f"  ✔ Smazáno zápasů: {deleted}")


def show_current_work() -> None:
    """Show queued/running jobs and active pipeline runs from the local DB."""
    print("\n=== Na čem aplikace aktuálně pracuje ===")
    active = ("PENDING", "CLAIMED", "RUNNING", "RETRY", "BLOCKED")
    marks = ",".join("?" for _ in active)
    conn = get_connection()
    try:
        jobs = conn.execute(f"""
            SELECT j.job_id, j.job_type, j.status, j.priority, j.worker_id, j.created_at,
                   j.started_at, j.run_id, j.match_id, j.payload_json,
                   th.name AS home_team, ta.name AS away_team
            FROM jobs j
            LEFT JOIN matches m ON m.id=j.match_id
            LEFT JOIN teams th ON th.id=m.home_team_id
            LEFT JOIN teams ta ON ta.id=m.away_team_id
            WHERE j.status IN ({marks})
            ORDER BY CASE j.status WHEN 'RUNNING' THEN 0 WHEN 'CLAIMED' THEN 1 ELSE 2 END,
                     j.priority DESC, j.created_at
        """, active).fetchall()
        pipelines = conn.execute("""
            SELECT p.run_id,p.match_id,p.state,p.started_at,p.updated_at,p.error_text,
                   th.name AS home_team,ta.name AS away_team
            FROM pipeline_runs p LEFT JOIN matches m ON m.id=p.match_id
            LEFT JOIN teams th ON th.id=m.home_team_id LEFT JOIN teams ta ON ta.id=m.away_team_id
            WHERE p.state NOT IN ('COMPLETED','FAILED','UNRESOLVED','CANCELLED')
            ORDER BY p.updated_at DESC
        """).fetchall()
    finally:
        conn.close()
    if not jobs and not pipelines:
        print("  Aplikace momentálně nemá žádnou čekající ani běžící úlohu.")
        return
    if jobs:
        print(f"\nÚlohy ({len(jobs)}):")
        for i, row in enumerate(jobs, 1):
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except (TypeError, ValueError):
                payload = {}
            target = (f"{row['home_team'] or '?'} vs {row['away_team'] or '?'}" if row["match_id"]
                      else payload.get("team_name") or payload.get("description") or "samostatný úkol")
            print(f"  {i}. {row['job_type']} — {target} | {row['status']} | run {row['run_id'] or '-'}")
            if row["worker_id"]:
                print(f"     Worker: {row['worker_id']}")
            print(f"     Vytvořeno: {row['created_at'] or '-'}; spuštěno: {row['started_at'] or '-'}")
    if pipelines:
        print(f"\nAktivní běhy analýz ({len(pipelines)}):")
        for row in pipelines:
            print(f"  {row['run_id']} | {row['home_team'] or '?'} vs {row['away_team'] or '?'} | "
                  f"{row['state']} | aktualizováno {row['updated_at'] or '-'}")
            if row["error_text"]:
                print(f"     Poznámka: {row['error_text']}")


def show_team_information() -> None:
    """List registered teams and display their saved profile facts and match history."""
    print("\n=== Zobrazení informací týmu ===")
    conn = get_connection()
    try:
        teams = conn.execute("""
            SELECT t.id,t.name,COUNT(s.id) AS snapshot_count,MAX(s.data_cutoff_at) AS latest_snapshot
            FROM teams t LEFT JOIN team_profile_snapshots s ON s.team_id=t.id
            GROUP BY t.id,t.name ORDER BY lower(t.name),t.id
        """).fetchall()
    finally:
        conn.close()
    if not teams:
        print("  V databázi zatím není žádný tým.")
        return
    print("\nTýmy:")
    for index, team in enumerate(teams, 1):
        state = f"profilů {team['snapshot_count']}" if team["snapshot_count"] else "bez uloženého profilu"
        print(f"  {index}. {team['name']} (ID {team['id']}; {state})")
    raw = input("Vyberte číslo nebo ID týmu (Enter = zpět): ").strip()
    if not raw:
        return
    selected = None
    if raw.isdigit():
        value = int(raw)
        if 1 <= value <= len(teams):
            selected = teams[value - 1]
        else:
            selected = next((team for team in teams if int(team["id"]) == value), None)
    if selected is None:
        print("  ! Neplatná volba týmu.")
        return

    conn = get_connection()
    try:
        snapshots = conn.execute("""
            SELECT data_cutoff_at,source_run_id,profile_json FROM team_profile_snapshots
            WHERE team_id=? ORDER BY data_cutoff_at DESC,id DESC
        """, (int(selected["id"]),)).fetchall()
        matches = conn.execute("""
            SELECT m.scheduled_at,m.competition,
                   CASE WHEN m.home_team_id=? THEN 'D' ELSE 'V' END AS side,
                   CASE WHEN m.home_team_id=? THEN ta.name ELSE th.name END AS opponent,
                   CASE WHEN m.home_team_id=? THEN s.home_goals ELSE s.away_goals END AS goals_for,
                   CASE WHEN m.home_team_id=? THEN s.away_goals ELSE s.home_goals END AS goals_against,
                   CASE WHEN m.home_team_id=? THEN s.home_xg ELSE s.away_xg END AS xg_for
            FROM matches m JOIN match_statistics s ON s.match_id=m.id
            LEFT JOIN teams th ON th.id=m.home_team_id LEFT JOIN teams ta ON ta.id=m.away_team_id
            WHERE (m.home_team_id=? OR m.away_team_id=?) AND s.home_goals IS NOT NULL AND s.away_goals IS NOT NULL
            ORDER BY m.scheduled_at DESC LIMIT 20
        """, (selected["id"],)*5 + (selected["id"],selected["id"])).fetchall()
    finally:
        conn.close()
    print(f"\n=== {selected['name']} (ID {selected['id']}) ===")
    if not snapshots:
        print("\n  Zatím nejsou uložené žádné ověřené informace o týmu.")
    for snap in snapshots:
        print(f"\nProfil k {snap['data_cutoff_at']} (run {snap['source_run_id']}):")
        try:
            profile = json.loads(snap["profile_json"] or "{}")
        except (TypeError, ValueError):
            profile = {}
        facts = profile.get("facts", []) if isinstance(profile, dict) else []
        if not facts:
            print("  (Profil neobsahuje uložená tvrzení.)")
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            subject = fact.get("subject") or selected["name"]
            predicate = fact.get("predicate") or "informace"
            value = fact.get("value") or ""
            confidence = fact.get("confidence")
            confidence_text = f"; důvěra {float(confidence):.2f}" if isinstance(confidence, (int,float)) else ""
            print(f"  • {subject} — {predicate}: {value}{confidence_text}")
            evidence = fact.get("evidence") or []
            for item in evidence[:3]:
                if isinstance(item, dict) and item.get("source_url"):
                    print(f"      Zdroj: {item['source_url']} (publikováno {item.get('published_at') or 'neuvedeno'})")
    print("\nPosledních uložených výsledků:")
    if not matches:
        print("  (Žádné výsledky zápasů.)")
    for row in matches:
        xg = f"; xG {row['xg_for']:.2f}" if row["xg_for"] is not None else ""
        print(f"  {row['scheduled_at'] or '?'} | {row['side']} vs {row['opponent'] or '?'} "
              f"({row['competition'] or '?'}) | {row['goals_for']}:{row['goals_against']}{xg}")


# ---------------------------------------------------------------------------
# Hlavní smyčka
# ---------------------------------------------------------------------------

def show_prediction_feedback() -> None:
    from app.statistics.prediction_feedback import prediction_feedback

    report = prediction_feedback(DB_PATH)
    print("\n=== Úspěšnost předzápasových predikcí ===")
    if not report["count"]:
        print("  Zatím nejsou uložené tipy k již odehraným zápasům.")
        return
    print(f"  Vyhodnocené zápasy: {report['count']}")
    print(f"  Přesnost 1-X-2: {report['accuracy_1x2']:.1%}")
    print(f"  Brier skóre: {report['brier']:.4f} (nižší je lepší)")
    print(f"  Přesné skóre: {report['exact_score_hit']:.1%}")
    print(f"  Průměrná chyba očekávaných gólů: {report['goals_mae']:.2f}")
    print("\n  Posledních vyhodnocených zápasů:")
    for item in report["matches"][:20]:
        predicted = f"{item['predicted'][0]}:{item['predicted'][1]}"
        actual = f"{item['actual'][0]}:{item['actual'][1]}"
        mark = "✓" if item["correct_1x2"] else "·"
        print(f"  {mark} {item['scheduled_at'][:10]} | {item['home']} – {item['away']} | "
              f"tip {predicted}, výsledek {actual} | {item['model_version']}")

MENU = """
========================================
   FOOTBALL ANALYSIS ENGINE — MENU
========================================
Hlavní menu:
  1. Přidat nový zápas
  2. Přidat tým
  3. Spustit analýzu pro zápas
  4. Zobrazit zápasy s analýzou
  5. Zobrazit výsledky analýzy
  6. Zkontrolovat stav analýzy
  7. Zobrazit všechny zápasy
  8. Smazat zadané zápasy
  9. Na čem aplikace aktuálně pracuje
 10. Zobrazení informací týmu
 11. Úspěšnost predikcí
 12. Konec
"""

ACTIONS = {
    "1": ("Přidat nový zápas", add_match),
    "2": ("Přidat tým", add_team),
    "3": ("Spustit analýzu pro zápas", run_analysis),
    "4": ("Zobrazit zápasy s analýzou", show_matches_with_analysis),
    "5": ("Zobrazit výsledky analýzy", show_analysis_results),
    "6": ("Zkontrolovat stav analýzy", check_analysis_status),
    "7": ("Zobrazit všechny zápasy", show_all_matches),
    "8": ("Smazat zadané zápasy", delete_entered_matches),
    "9": ("Na čem aplikace aktuálně pracuje", show_current_work),
    "10": ("Zobrazení informací týmu", show_team_information),
    "11": ("Úspěšnost predikcí", show_prediction_feedback),
}


def main() -> None:
    _load_local_env()
    while True:
        print(MENU)
        choice = input("Vyberte volbu (1-12): ").strip()
        if choice == "12":
            print("Ukončuji. Na shledanou!")
            break
        action = ACTIONS.get(choice)
        if not action:
            print("  ! Neplatná volba, zkuste to znovu.")
            continue
        try:
            action[1]()
        except KeyboardInterrupt:
            print("\n  (Akce přerušena.)")
        except Exception as e:
            print(f"  ! Neočekávaná chyba: {e}")
        input("\nStiskněte Enter pro návrat do menu...")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nUkončuji. Na shledanou!")
