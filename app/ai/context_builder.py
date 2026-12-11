import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

from app.statistics.team_features import metric_availability
from app.research.staleness import max_age_days_for, TIME_SENSITIVE_MAX_AGE_DAYS


class ContextBuilder:
    def __init__(self, repository=None, db_path: str = "database/football.db"):
        self.repository = repository
        self.db_path = db_path

    def enrich_match_info(self, match_info: Dict[str, Any], match_id: Optional[int]) -> Dict[str, Any]:
        info = dict(match_info or {})
        if not match_id and ("match_id" in info or "id" in info):
            match_id = info.get("match_id") or info.get("id")

        if match_id and self.db_path:
            try:
                with sqlite3.connect(self.db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    row = conn.execute("""
                        SELECT m.id as match_id, m.home_team_id, m.away_team_id, m.scheduled_at, m.venue,
                               th.name as home_team, ta.name as away_team, COALESCE(c.name, m.competition, '') as competition
                        FROM matches m
                        LEFT JOIN teams th ON m.home_team_id = th.id
                        LEFT JOIN teams ta ON m.away_team_id = ta.id
                        LEFT JOIN competitions c ON m.competition_id = c.id
                        WHERE m.id = ?
                    """, (match_id,)).fetchone()
                    if row:
                        if not info.get("home_team"):
                            info["home_team"] = row["home_team"] or f"Team_{row['home_team_id'] if 'home_team_id' in row.keys() else match_id}"
                        if not info.get("away_team"):
                            info["away_team"] = row["away_team"] or f"Team_{row['away_team_id'] if 'away_team_id' in row.keys() else match_id}"
                        if not info.get("competition"):
                            info["competition"] = row["competition"] or "Unknown Competition"
                        if not info.get("scheduled_at") and row["scheduled_at"]:
                            info["scheduled_at"] = row["scheduled_at"]
                        if not info.get("venue") and row["venue"]:
                            info["venue"] = row["venue"]

                    if not info.get("data_cutoff_at") and not info.get("cutoff_datetime") and not info.get("cutoff"):
                        r_row = None
                        if info.get("run_id"):
                            r_row = conn.execute("SELECT data_cutoff_at FROM pipeline_runs WHERE run_id = ?", (str(info["run_id"]),)).fetchone()
                        elif info.get("run_db_id"):
                            r_row = conn.execute("SELECT pr.data_cutoff_at FROM pipeline_runs pr JOIN runs r ON r.run_id = pr.run_id WHERE r.id = ?", (int(info["run_db_id"]),)).fetchone()
                        if r_row and r_row["data_cutoff_at"]:
                            info["data_cutoff_at"] = r_row["data_cutoff_at"]
            except Exception as err:
                logger.warning(f"Failed to enrich match_info from DB: {err}")

        cutoff_candidates = [
            info.get("data_cutoff_at"),
            info.get("cutoff_datetime"),
            info.get("cutoff")
        ]
        non_null_candidates = [c for c in cutoff_candidates if c is not None and str(c).strip() != ""]

        parsed_candidates = []
        has_invalid = False
        for cand in non_null_candidates:
            try:
                from app.orchestrator.match_resolver import parse_to_utc
                parsed_candidates.append(parse_to_utc(cand))
            except Exception:
                has_invalid = True

        has_conflict = False
        if len(parsed_candidates) > 1:
            first_c = parsed_candidates[0]
            if any(c != first_c for c in parsed_candidates[1:]):
                has_conflict = True

        if not non_null_candidates or has_invalid or has_conflict:
            info["data_cutoff_at"] = None
        else:
            info["data_cutoff_at"] = parsed_candidates[0].isoformat()

        info["match_id"] = match_id
        return info

    def load_claims_from_db(self, match_id: int, run_db_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Load real claims and their supporting evidence from database."""
        claims_list = []
        if not match_id or not self.db_path:
            return claims_list

        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                query = "SELECT * FROM claims WHERE match_id = ? AND status IN ('VALID', 'VERIFIED')"
                params: List[Any] = [match_id]
                if run_db_id is not None:
                    query += " AND run_id = ?"
                    params.append(run_db_id)

                claim_rows = conn.execute(query, params).fetchall()

                for c_row in claim_rows:
                    claim_id = c_row["id"]
                    ev_rows = conn.execute("""
                        SELECT e.*, d.url as source_url, d.published_at
                        FROM claim_evidence ce
                        JOIN evidence e ON ce.evidence_id = e.id
                        JOIN documents d ON e.document_id = d.id
                        WHERE ce.claim_id = ?
                    """, (claim_id,)).fetchall()

                    evidence_list = []
                    for ev in ev_rows:
                        evidence_list.append({
                            "evidence_id": ev["id"],
                            "source_url": ev["source_url"],
                            "text_fragment": ev["quoted_text"] or ev["extracted_value"],
                            "published_at": ev["published_at"],
                            "confidence": ev["confidence"]
                        })

                    text = c_row["claim_text"] or ""
                    ctype = c_row["claim_type"] or ""
                    marker = f" {ctype} " if ctype else ""
                    if marker and marker in text:
                        subject, _, obj = text.partition(marker)
                        predicate = ctype
                    else:
                        parts = text.split(" ", 2)
                        subject = parts[0] if parts else ""
                        predicate = parts[1] if len(parts) > 1 else ctype
                        obj = parts[2] if len(parts) > 2 else ""
                    obj = obj or c_row["normalized_claim"] or ""

                    claims_list.append({
                        "claim_id": claim_id,
                        "subject": subject,
                        "predicate": predicate,
                        "object": obj,
                        "normalized_value": c_row["normalized_claim"],
                        "confidence": c_row["confidence"] or 0.5,
                        "status": c_row["status"] or "VALID",
                        "date_source": c_row["date_source"] if "date_source" in c_row.keys() else None,
                        "evidence": evidence_list
                    })
        except Exception as err:
            logger.warning(f"Failed to load claims from DB: {err}")

        return claims_list

    def load_statistics_from_db(self, match_id: int) -> Dict[str, Any]:
        """Load statistics from database if available."""
        if not match_id or not self.db_path:
            return {}

        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT * FROM match_statistics WHERE match_id = ?", (match_id,)).fetchone()
                if row:
                    return dict(row)
        except Exception as err:
            logger.warning(f"Failed to load statistics from DB: {err}")

        return {}

    @staticmethod
    def _resolve_run_ref(conn: sqlite3.Connection, match_info: Dict[str, Any],
                         run_db_id: Optional[int]) -> tuple:
        """Vrátí (runs.id, runs.run_id) pro daný běh, nebo (None, None).

        match_predictions.run_id je textové runs.run_id, statistical_snapshots.run_id
        je číselné runs.id, proto je potřeba znát obě hodnoty.
        """
        if run_db_id is None:
            run_db_id = match_info.get("run_db_id")
        row = None
        if run_db_id is not None:
            row = conn.execute("SELECT id, run_id FROM runs WHERE id = ?", (int(run_db_id),)).fetchone()
        elif match_info.get("run_id"):
            row = conn.execute("SELECT id, run_id FROM runs WHERE run_id = ?", (str(match_info["run_id"]),)).fetchone()
        return (int(row[0]), str(row[1])) if row else (None, None)

    def load_run_research_state(self, run_id: str) -> Dict[str, Any]:
        """TODO bod 19: stav běhu a researchu pro označení predikce (read-only, bez dopčítání)."""
        if not run_id or not self.db_path:
            return {}
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                run = conn.execute(
                    "SELECT state, error_text FROM pipeline_runs WHERE run_id = ?", (str(run_id),)
                ).fetchone()
                tasks = conn.execute(
                    "SELECT status, required FROM research_tasks WHERE run_id = ?", (str(run_id),)
                ).fetchall()
        except Exception as err:
            logger.warning(f"Failed to load run research state: {err}")
            return {}
        by_status: Dict[str, int] = {}
        required_total = required_success = 0
        for task in tasks:
            status = str(task["status"] or "PLANNED").upper()
            by_status[status] = by_status.get(status, 0) + 1
            if task["required"]:
                required_total += 1
                if status == "SUCCESS":
                    required_success += 1
        return {
            "run_state": str(run["state"]) if run else None,
            "run_state_reason": str(run["error_text"]) if run and run["error_text"] else None,
            "tasks_total": len(tasks),
            "tasks_by_status": by_status,
            "required_total": required_total,
            "required_successful": required_success,
            "required_fulfilled": bool(required_total) and required_success == required_total,
        }

    def load_prediction_from_db(self, match_id: int, match_info: Optional[Dict[str, Any]] = None,
                                run_db_id: Optional[int] = None, same_run_only: bool = False) -> Dict[str, Any]:
        """Načte uloženou predikci skóre ze statistického modelu (match_predictions).

        Přednost má predikce stejného běhu; jinak nejnovější predikce zápasu
        s data_cutoff_at nepozdějším než cutoff kontextu. Nic se nedopočítává.
        """
        match_info = match_info or {}
        if not match_id or not self.db_path:
            return {}
        cutoff = match_info.get("data_cutoff_at")
        cutoff_sql = " AND julianday(data_cutoff_at) <= julianday(?)" if cutoff else ""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                _, run_text = self._resolve_run_ref(conn, match_info, run_db_id)
                row = None
                if run_text:
                    params: List[Any] = [match_id, run_text] + ([cutoff] if cutoff else [])
                    row = conn.execute(
                        "SELECT * FROM match_predictions WHERE match_id = ? AND run_id = ?" + cutoff_sql,
                        params,
                    ).fetchone()
                if row is None and not same_run_only:
                    params = [match_id] + ([cutoff] if cutoff else [])
                    row = conn.execute(
                        "SELECT * FROM match_predictions WHERE match_id = ?" + cutoff_sql +
                        " ORDER BY julianday(data_cutoff_at) DESC, id DESC LIMIT 1",
                        params,
                    ).fetchone()
                if row is None:
                    return {}

                factors = None
                if "factors_json" in row.keys() and row["factors_json"]:
                    try:
                        factors = json.loads(row["factors_json"])
                    except (ValueError, TypeError):
                        factors = None

                try:
                    scores = json.loads(row["score_probabilities_json"] or "{}")
                except (ValueError, TypeError):
                    scores = {}
                if not isinstance(scores, dict):
                    scores = {}
                top_scores = dict(sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:3])
                tip_factors = factors if isinstance(factors, dict) else {}
                tip_outcome = tip_factors.get("tip_outcome")
                tip_note = ("Tipované skóre odpovídá pravděpodobnějšímu výsledku 1X2; "
                            "nejpravděpodobnější přesné skóre může být jiné.")
                research_state = self.load_run_research_state(row["run_id"])
                analysis_label, analysis_note = self._analysis_label(research_state, tip_factors)
                return {
                    "model_version": row["model_version"],
                    "run_id": row["run_id"],
                    "data_cutoff_at": row["data_cutoff_at"],
                    "sample_size": row["sample_size"],
                    "predicted_score": f"{row['predicted_home_goals']}-{row['predicted_away_goals']}",
                    "predicted_score_probability": tip_factors.get("predicted_score_probability"),
                    "most_likely_score": tip_factors.get("modal_score"),
                    "most_likely_score_probability": tip_factors.get("modal_score_probability"),
                    "tip_outcome": tip_outcome,
                    "tip_is_modal_score": tip_factors.get("tip_is_modal_score"),
                    "tip_note": None if tip_factors.get("tip_is_modal_score") else tip_note if tip_outcome else None,
                    "expected_goals": {
                        "home": row["expected_home_goals"],
                        "away": row["expected_away_goals"],
                    },
                    "probabilities_1x2": {
                        "home_win": row["home_win_probability"],
                        "draw": row["draw_probability"],
                        "away_win": row["away_win_probability"],
                    },
                    "top_scores": top_scores,
                    "prior_only": factors.get("prior_only") if isinstance(factors, dict) else None,
                    "data_basis": tip_factors.get("data_basis") if isinstance(factors, dict) else None,
                    "uncertainty": tip_factors.get("uncertainty") if isinstance(factors, dict) else None,
                    "run_state": research_state.get("run_state"),
                    "run_state_reason": research_state.get("run_state_reason"),
                    "research_state": research_state or None,
                    "analysis_label": analysis_label,
                    "analysis_note": analysis_note,
                }
        except Exception as err:
            logger.warning(f"Failed to load prediction from DB: {err}")
            return {}

    @staticmethod
    def _analysis_label(research_state: Dict[str, Any], tip_factors: Dict[str, Any]) -> tuple:
        """TODO bod 19: „kompletní analýza“ jen při splněných požadavcích běhu; jinak explicitní omezení."""
        state = research_state.get("run_state")
        prior_only = bool(tip_factors.get("prior_only"))
        if state == "COMPLETED" and research_state.get("required_fulfilled", False):
            return "kompletní analýza", None
        if state == "COMPLETED":
            return ("predikce dokončena s omezeným researchem",
                    "Běh dokončen, ale povinné research domény nebyly plně pokryty.")
        if state in ("UNRESOLVED", "FAILED"):
            reason = research_state.get("run_state_reason")
            note = "Běh skončil " + state + ": výzkumný kontext nebyl úplný."
            if reason:
                note += " Důvod: " + str(reason)
            if prior_only:
                note += " Statistika vychází pouze z prioru (insufficient data)."
            return "predikce dokončena s omezeným researchem", note
        if prior_only:
            return "predikce dokončena s omezeným researchem", (
                "Statistika vychází pouze z prioru (insufficient data).")
        return "predikce bez potvrzeného stavu běhu", None

    def load_snapshots_from_db(self, match_id: int, match_info: Optional[Dict[str, Any]] = None,
                               run_db_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Načte statistické snapshoty (např. forma) zápasu ≤ cutoff, nejnovější na (tým, metriku)."""
        match_info = match_info or {}
        if not match_id or not self.db_path:
            return []
        cutoff = match_info.get("data_cutoff_at")
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                run_int, _ = self._resolve_run_ref(conn, match_info, run_db_id)
                match = conn.execute(
                    "SELECT home_team_id, away_team_id FROM matches WHERE id = ?", (match_id,)
                ).fetchone()
                if not match:
                    return []
                sql = ("SELECT team_id, metric, value, sample_size, coverage, data_cutoff_at, calculation_version "
                       "FROM statistical_snapshots WHERE match_id = ?")
                params: List[Any] = [match_id]
                if run_int is not None:
                    sql += " AND run_id = ?"
                    params.append(run_int)
                if cutoff:
                    sql += " AND julianday(data_cutoff_at) <= julianday(?)"
                    params.append(cutoff)
                sql += " ORDER BY id DESC"

                sides = {match["home_team_id"]: "home", match["away_team_id"]: "away"}
                seen = set()
                snapshots: List[Dict[str, Any]] = []
                for r in conn.execute(sql, params).fetchall():
                    key = (r["team_id"], r["metric"])
                    if key in seen:
                        continue
                    seen.add(key)
                    snapshot = {
                        "team": sides.get(r["team_id"]),
                        "metric": r["metric"],
                        "value": r["value"],
                        "sample_size": r["sample_size"],
                        "coverage": r["coverage"],
                        "data_cutoff_at": r["data_cutoff_at"],
                        "calculation_version": r["calculation_version"],
                    }
                    # TODO 11.34: metrika bez dat feedu je označen jako nepodporovaná, ne jako chybějící hodnota.
                    availability = metric_availability(r["metric"], r["value"], r["sample_size"])
                    if availability:
                        snapshot["availability"] = availability
                    snapshots.append(snapshot)
                return snapshots
        except Exception as err:
            logger.warning(f"Failed to load statistical snapshots from DB: {err}")
            return []

    def load_statistical_output(self, match_id: int, match_info: Optional[Dict[str, Any]] = None,
                                run_db_id: Optional[int] = None) -> Dict[str, Any]:
        """Výstup statistického enginu pro AI: klíč `prediction` a `snapshots` (jen pokud existují)."""
        output: Dict[str, Any] = {}
        prediction = self.load_prediction_from_db(match_id, match_info, run_db_id)
        if prediction:
            output["prediction"] = prediction
        snapshots = self.load_snapshots_from_db(match_id, match_info, run_db_id)
        if snapshots:
            output["snapshots"] = snapshots
        return output

    @staticmethod
    def _calculate_freshness_score(claims: List[Dict[str, Any]]) -> float:
        dates = []
        now = datetime.now(timezone.utc)
        for claim in claims:
            for ev in claim.get("evidence", []):
                value = ev.get("published_at")
                if not value:
                    continue
                try:
                    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt <= now:
                        dates.append(dt)
                except (TypeError, ValueError):
                    continue
        if not dates:
            return 0.0
        ages = [(now - dt).total_seconds() / 3600.0 for dt in dates]
        scores = [max(0.0, 1.0 - age / (30.0 * 24.0)) for age in ages]
        return round(sum(scores) / len(scores), 2)

    @staticmethod
    def _drop_stale_evidence(claims: List[Dict[str, Any]], max_age_days: int,
                             now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Běh M975: AI postavila faktor „Slovácko má letos 1 výhru, 7 proher“ na důkazu starém ~14 let (audit
        `stale_evidence` 125 086 h). Dle `published_at` starší důkaz než `max_age_days` se do kontextu AI nedostane;
        claim, který tak přijde o veškerou evidenci, se vyřadí. Důkaz bez data se nemění (audit ho označí zvlášť).
        Stejně se vyřadí evidence, jejíž text je UI/cookie šum (`sentence_is_relevant`) – stará evidence se při dalších
        bězích znovu připojuje a nový filtr extraktoru ji neovlivní."""
        from app.research.relevance_filter import sentence_is_relevant, is_table_noise
        if max_age_days <= 0:
            max_age_days = 10 ** 9
        now = now or datetime.now(timezone.utc)
        kept: List[Dict[str, Any]] = []
        for claim in claims:
            # Běh M976_1b8d: claim „Slovácko:profile:…StatisticsPldWDLGFGAGDPPGLast…“ měl šum v textu claimu; kontroluje se i on.
            claim_text = f"{claim.get('subject') or ''} {claim.get('object') or claim.get('normalized_value') or ''}"
            if is_table_noise(claim_text):
                continue
            evidence = claim.get("evidence") or []
            # TODO 11.35: limit podle domény (365 dní časově senzitivní, 10 let H2H/rivalita), jinak max_age_days.
            domain_limit = max_age_days_for(claim.get("predicate"))
            claim_limit = max_age_days if domain_limit is None else (
                domain_limit if max_age_days >= 10 ** 9 else (
                    min(max_age_days, domain_limit) if domain_limit == TIME_SENSITIVE_MAX_AGE_DAYS else domain_limit))
            fresh = []
            for ev in evidence:
                value = ev.get("published_at")
                stale = False
                if value:
                    try:
                        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        stale = (now - dt).days > claim_limit
                    except (TypeError, ValueError):
                        stale = False
                if not stale:
                    text = ev.get("text_fragment") or ev.get("excerpt") or ""
                    if text and not sentence_is_relevant(str(text)):
                        stale = True
                if not stale:
                    fresh.append(ev)
            if evidence and not fresh:
                continue
            kept.append({**claim, "evidence": fresh} if len(fresh) != len(evidence) else claim)
        return kept

    # Nejvyšší počet claimů jednoho predikátu v AI kontextu, když je třeba výběr zkracovat (0 = bez limitu).
    PREDICATE_CAPS: Dict[str, int] = {"rivalry_context": 5}

    @staticmethod
    def _newest_evidence_date(claim: Dict[str, Any]) -> str:
        """Nejnovější `published_at` z důkazů claimu (ISO řetězec); bez data prázdný řetězec = nejnižší priorita."""
        dates = [str(ev.get("published_at")) for ev in (claim.get("evidence") or []) if ev.get("published_at")]
        return max(dates) if dates else ""

    @staticmethod
    def _select_balanced_claims(claims: List[Dict[str, Any]], max_claims: int) -> List[Dict[str, Any]]:
        """Vybere až `max_claims` tvrzení vyváženě podle `predicate` (round-robin, uvnitř skupiny
        podle důvěryhodnosti). Čisté řazení podle důvěryhodnosti nechalo několik hlučných typů
        (např. opakované tvrzení stejného typu) zaplnit celý kontext, takže AI neviděla absence, formu ani sestavy.
        Výsledek je seřazen podle důvěryhodnosti; vejdou-li se všechna tvrzení, je shodný s původním řazením."""
        by_conf = sorted(claims, key=lambda c: c.get("confidence", 0.0), reverse=True)
        if len(by_conf) <= max_claims:
            return by_conf
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for claim in by_conf:
            groups.setdefault(str(claim.get("predicate") or ""), []).append(claim)
        # Běh 9ae1: ~15 historických rekordů hráčů v derby (důvěryhodnost 1,00) zabralo polovinu kontextu RIVALRY.
        # U predikátů s limitem se preferují novější důkazy (published_at), pak důvěryhodnost, a vezme se nejvýše N.
        for predicate, default_cap in ContextBuilder.PREDICATE_CAPS.items():
            queue = groups.get(predicate)
            if not queue:
                continue
            try:
                cap = int(os.getenv("FAE_AI_RIVALRY_MAX_CLAIMS", str(default_cap))) if predicate == "rivalry_context" else default_cap
            except ValueError:
                cap = default_cap
            if cap > 0 and len(queue) > cap:
                queue.sort(key=lambda c: (ContextBuilder._newest_evidence_date(c), c.get("confidence", 0.0)), reverse=True)
                groups[predicate] = queue[:cap]
        selected: List[Dict[str, Any]] = []
        queues = list(groups.values())
        while len(selected) < max_claims and any(queues):
            for queue in queues:
                if queue and len(selected) < max_claims:
                    selected.append(queue.pop(0))
        return sorted(selected, key=lambda c: c.get("confidence", 0.0), reverse=True)

    @staticmethod
    def _trim_to_chars(data: Any, max_chars: int) -> Any:
        """Serializuje data do JSON a ořízne na max_chars znaků; vrátí zkrácený string."""
        serialized = json.dumps(data, ensure_ascii=False)
        if len(serialized) <= max_chars:
            return data
        return serialized[:max_chars]

    def build_context(
        self,
        match_info: Dict[str, Any],
        claims: Optional[List[Dict[str, Any]]] = None,
        statistics: Optional[Dict[str, Any]] = None,
        conflicts: Optional[List[Dict[str, Any]]] = None,
        max_claims: int = 30,
        max_evidence_per_claim: int = 3,
        max_excerpt_chars: int = 500,
        run_db_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        max_team_profile_chars = max(500, int(os.getenv("FAE_AI_MAX_TEAM_PROFILE_CHARS", "3000")))
        max_match_context_chars = max(500, int(os.getenv("FAE_AI_MAX_MATCH_CONTEXT_CHARS", "2000")))
        match_id = match_info.get("match_id") or match_info.get("id")
        if run_db_id is not None and "run_db_id" not in match_info:
            match_info = dict(match_info)
            match_info["run_db_id"] = run_db_id
        enriched_match_info = self.enrich_match_info(match_info, match_id)

        if claims is None and match_id and self.db_path:
            claims = self.load_claims_from_db(int(match_id), run_db_id)
        else:
            claims = list(claims) if claims is not None else []

        if statistics is None and match_id and self.db_path:
            statistics = self.load_statistics_from_db(int(match_id))
            # Predikce a snapshoty statistického modelu (jen čtení; nic se nedopočítává).
            statistics.update(self.load_statistical_output(int(match_id), enriched_match_info, run_db_id))
        else:
            statistics = dict(statistics) if statistics is not None else {}

        if conflicts is None:
            conflicts = []

        # TODO bod 39: explicitní log o oříznutí kontextu (viditelné v AI worker logu,
        # důležité pro 8GB notebooky s omezenou pamětí na prompt).
        _input_claims = len(claims)
        _age_days = int(os.getenv("FAE_AI_MAX_EVIDENCE_AGE_DAYS", "730"))
        claims = self._drop_stale_evidence(claims, _age_days)
        _stale_dropped = _input_claims - len(claims)

        sorted_claims = self._select_balanced_claims(claims, max_claims)
        _balanced_dropped = len(claims) - len(sorted_claims)
        if _stale_dropped or _balanced_dropped:
            logger.info(
                "ContextBuilder: oříznuto %d zastaralých claims (stáří než %d dní) "
                "a %d claims nad limit max_claims=%d (vstup %d).",
                _stale_dropped, _age_days, _balanced_dropped, max_claims, _input_claims,
            )

        formatted_claims = []
        source_urls = set()
        publisher_domains = set()
        official_domains = set()

        _evidence_dropped = sum(
            max(0, len(c.get("evidence", [])) - max_evidence_per_claim)
            for c in sorted_claims
        )
        if _evidence_dropped:
            logger.info(
                "ContextBuilder: oříznuto %d evidence záznamů (max %d na claim).",
                _evidence_dropped, max_evidence_per_claim,
            )

        for c in sorted_claims:
            evidence_list = c.get("evidence", [])
            formatted_ev = []
            for ev in evidence_list[:max_evidence_per_claim]:
                url = ev.get("source_url") or ev.get("url")
                if url:
                    source_urls.add(url)
                    try:
                        domain = urlparse(url).netloc.lower().removeprefix("www.")
                    except Exception:
                        domain = ""
                    if domain:
                        publisher_domains.add(domain)
                    source_type = str(ev.get("source_type") or ev.get("source") or "").lower()
                    if source_type.startswith("official"):
                        official_domains.add(domain)

                formatted_ev.append({
                    "evidence_id": ev.get("id") or ev.get("evidence_id"),
                    "source": ev.get("source", "unknown"),
                    "url": url,
                    "published_at": ev.get("published_at"),
                    "excerpt": (ev.get("text_fragment") or ev.get("excerpt", ""))[:max_excerpt_chars]
                })

            formatted_claims.append({
                "claim_id": c.get("id") or c.get("claim_id"),
                "subject": c.get("subject"),
                "predicate": c.get("predicate"),
                "object": c.get("object") or c.get("normalized_value"),
                "confidence": c.get("confidence", 0.5),
                "status": c.get("status", "VALID"),
                "evidence": formatted_ev
            })

        missing_fields = []
        if not claims:
            missing_fields.append("claims")
        if not statistics:
            missing_fields.append("statistics")

        total_sources = len(source_urls)
        independent_sources = len(publisher_domains)
        conflicts_count = len(conflicts)

        score = 1.0
        if not claims:
            score -= 0.4
        if not statistics:
            score -= 0.3
        if conflicts_count > 0:
            score -= min(0.2, conflicts_count * 0.05)
        score = max(0.0, min(1.0, round(score, 2)))

        data_quality = {
            "score": score,
            "source_count": total_sources,
            "independent_sources": independent_sources,
            "official_sources": len({d for d in official_domains if d}),
            "conflicts": conflicts_count,
            "freshness_score": self._calculate_freshness_score(formatted_claims),
            "missing_data": missing_fields
        }

        return {
            "match": enriched_match_info,
            "statistics": statistics,
            "claims": formatted_claims,
            "team_profiles": self.load_team_profiles(enriched_match_info, max_chars=max_team_profile_chars),
            "match_context": self.load_match_context(enriched_match_info, max_chars=max_match_context_chars),
            "conflicts": conflicts,
            "data_quality": data_quality
        }

    def load_team_profiles(self, match_info: Dict[str, Any], max_chars: int = 0) -> Dict[str, Any]:
        """Load the newest stored team snapshots not newer than this run cutoff."""
        match_id = match_info.get("match_id")
        if not match_id or not self.db_path:
            return {}
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                match = conn.execute("SELECT home_team_id, away_team_id FROM matches WHERE id=?", (int(match_id),)).fetchone()
                if not match:
                    return {}
                cutoff = match_info.get("data_cutoff_at")
                profiles = {}
                for side, key in (("home", "home_team_id"), ("away", "away_team_id")):
                    team_id = match[key]
                    if team_id is None:
                        continue
                    if cutoff:
                        row = conn.execute("""SELECT profile_json, data_cutoff_at FROM team_profile_snapshots
                            WHERE team_id=? AND data_cutoff_at<=? ORDER BY data_cutoff_at DESC, id DESC LIMIT 1""", (team_id, cutoff)).fetchone()
                    else:
                        row = conn.execute("SELECT profile_json, data_cutoff_at FROM team_profile_snapshots WHERE team_id=? ORDER BY data_cutoff_at DESC, id DESC LIMIT 1", (team_id,)).fetchone()
                    if row:
                        loaded = json.loads(row["profile_json"])
                        if max_chars > 0:
                            trimmed = self._trim_to_chars(loaded, max_chars)
                            if not isinstance(trimmed, (dict, list)):
                                logger.info(
                                    "ContextBuilder: týmový profil (%s) oříznut na %d znaků "
                                    "(FAE_AI_MAX_TEAM_PROFILE_CHARS).", side, max_chars,
                                )
                            loaded = trimmed
                        profiles[side] = {"as_of": row["data_cutoff_at"], "profile": loaded}
                return profiles
        except (sqlite3.Error, ValueError, TypeError):
            logger.exception("Unable to load reusable team profiles")
            return {}

    def load_match_context(self, match_info: Dict[str, Any], max_chars: int = 0) -> Dict[str, Any]:
        match_id = match_info.get("match_id")
        run_id = match_info.get("run_id")
        run_db_id = match_info.get("run_db_id")
        if not match_id or not self.db_path:
            return {}
        try:
            with sqlite3.connect(self.db_path) as conn:
                if not run_id and run_db_id is not None:
                    row = conn.execute("SELECT run_id FROM runs WHERE id=?", (int(run_db_id),)).fetchone()
                    run_id = row[0] if row else None
                if not run_id:
                    return {}
                row = conn.execute("SELECT context_json FROM match_context_snapshots WHERE match_id=? AND run_id=?", (int(match_id), str(run_id))).fetchone()
                if not row:
                    return {}
                loaded = json.loads(row[0])
                if max_chars > 0:
                    trimmed = self._trim_to_chars(loaded, max_chars)
                    if not isinstance(trimmed, (dict, list)):
                        logger.info(
                            "ContextBuilder: match context oříznut na %d znaků "
                            "(FAE_AI_MAX_MATCH_CONTEXT_CHARS).", max_chars,
                        )
                    loaded = trimmed
                return loaded
        except (sqlite3.Error, ValueError, TypeError):
            logger.exception("Unable to load match context snapshot")
            return {}
