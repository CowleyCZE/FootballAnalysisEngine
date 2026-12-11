import json
import os
import sqlite3
import uuid
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from app.audit.db import init_audit_tables
from app.audit.freshness import FreshnessChecker, data_type_for_predicate
from app.audit.conflict_detector import ConflictDetector
from app.audit.evidence_checker import EvidenceChecker
from app.audit.consistency import ConsistencyChecker
from app.audit.repair_queue import RepairQueue
from app.research.cutoff_filter import CutoffFilter
from app.ai.remote_client import PROVIDER_DEFAULTS, RemoteLLMClient, extract_json_payload
from app.orchestrator.match_resolver import parse_to_utc

logger = logging.getLogger(__name__)


class AdversarialAuditor:
    def __init__(self, db_path: str = "database/football.db", log_dir: str = "logs/audit",
                 llm_client: Optional[Any] = None):
        self.db_path = db_path
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        init_audit_tables(self.db_path)
        # Volitelný LLM klient pro cross-check (bod Audit/LLM vrstva); testy ho
        # injektují, produkce si ho vytváří až při zapnutém FAE_AUDIT_LLM=1.
        self._llm_client = llm_client

    def audit(
        self,
        match_id: int,
        ai_run_id: str,
        ai_analysis: Dict[str, Any],
        claims: List[Dict[str, Any]],
        statistics: Dict[str, Any],
        max_cycles: int = 3,
        current_cycle: int = 1,
        data_cutoff_at: Any = None,
        pipeline_run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        run_id = str(uuid.uuid4())  # identifikátor tohoto auditu (audit_id)
        issues = []

        if ai_analysis.get("composition") == "deterministic_statistical":
            # TODO 11.29: závěr složen deterministicky z tipu a statistik; AI výstup chybí – jen varování (neovlivňuje skóre).
            reasons = " | ".join(str(r) for r in (ai_analysis.get("ai_failure_reasons") or []))[:500]
            issues.append({
                "type": "ai_analysis_unavailable",
                "severity": "WARNING",
                "description": "AI analytická vrstva neposkytla použitelný výstup; závěr je složen deterministicky ze statistického modelu."
                               + (f" {reasons}" if reasons else ""),
                "evidence_ids": [],
                "requires_research": False,
            })

        if ai_analysis.get("status") == "insufficient_data":
            reason = "AI analytická vrstva neposkytla použitelný výstup."
            missing_data = ai_analysis.get("data_quality", {}).get("missing_data") or []
            if missing_data:
                reason = f"{reason} {' '.join(str(item) for item in missing_data)}"
            issues.append({
                "type": "ai_analysis_unavailable",
                # AI is an optional explanatory layer. The deterministic
                # statistics/exact-score prediction remains auditable and
                # usable when local Ollama is offline or times out.
                "severity": "WARNING",
                "description": reason,
                "evidence_ids": [],
                "requires_research": False,
            })

        # 1. Evidence Audit & Hallucination Check
        available_ev_ids = []
        for c in claims:
            for ev in c.get("evidence", []):
                eid = ev.get("id") or ev.get("evidence_id")
                if eid is not None:
                    available_ev_ids.append(eid)

        ev_issues = EvidenceChecker.check_ai_evidence(ai_analysis, available_ev_ids)
        issues.extend(ev_issues)

        # 2. Cutoff & Freshness Audit
        cutoff_candidates = [
            data_cutoff_at,
            ai_analysis.get("data_cutoff_at"),
            ai_analysis.get("cutoff_datetime"),
            ai_analysis.get("cutoff"),
            ai_analysis.get("match", {}).get("data_cutoff_at"),
            ai_analysis.get("match", {}).get("cutoff_datetime"),
            ai_analysis.get("match", {}).get("cutoff"),
        ]
        non_null_candidates = [c for c in cutoff_candidates if c is not None and str(c).strip() != ""]

        cutoff_raw = non_null_candidates[0] if non_null_candidates else None

        parsed_cutoff = None
        cutoff_valid = False
        if cutoff_raw:
            try:
                parsed_cutoff = parse_to_utc(cutoff_raw)
                cutoff_valid = True
            except Exception as e:
                logger.warning(f"Invalid data_cutoff_at format '{cutoff_raw}': {e}")
                cutoff_valid = False

        # Parse all provided non-null candidates and ensure none are invalid
        parsed_candidates = []
        has_invalid_candidate = False

        if not non_null_candidates:
            cutoff_valid = False
        else:
            for cand in non_null_candidates:
                try:
                    p = parse_to_utc(cand)
                    parsed_candidates.append(p)
                except Exception as e:
                    logger.warning(f"Invalid candidate data_cutoff_at format '{cand}': {e}")
                    has_invalid_candidate = True

        has_conflicting_cutoff = False
        if len(parsed_candidates) > 1:
            first_c = parsed_candidates[0]
            if any(c != first_c for c in parsed_candidates[1:]):
                has_conflicting_cutoff = True

        if not non_null_candidates or (has_invalid_candidate and not parsed_candidates):
            cutoff_valid = False
            issues.append({
                "type": "cutoff_missing",
                "severity": "CRITICAL",
                "description": "Není k dispozici žádný platný data_cutoff_at pro audit.",
                "evidence_ids": [],
                "requires_research": False,
            })
        elif has_invalid_candidate or has_conflicting_cutoff:
            cutoff_valid = False
            desc = "Detekována neplatná hodnota data_cutoff_at v některém z polí." if has_invalid_candidate else "Detekovány konfliktní hodnoty data_cutoff_at v různých polích."
            issues.append({
                "type": "cutoff_violation",
                "severity": "CRITICAL",
                "description": desc,
                "evidence_ids": [],
                "requires_research": False,
            })
        else:
            parsed_cutoff = parsed_candidates[0]
            cutoff_valid = True

        for c in claims:
            for ev in c.get("evidence", []):
                pub_at = ev.get("published_at")
                eid = ev.get("id") or ev.get("evidence_id")

                if cutoff_valid and parsed_cutoff:
                    # Official club and league pages often omit publication
                    # metadata. Unknown date is not proof of a cutoff breach;
                    # retain the evidence with a reduced-quality warning.
                    if pub_at is None:
                        issues.append({
                            "type": "cutoff_violation",
                            "severity": "MEDIUM",
                            "description": f"Důkaz ID {eid} nemá ověřitelné datum publikace; byl přijat s omezenou důvěrou.",
                            "evidence_ids": [eid] if eid else [],
                            "requires_research": False,
                        })
                        continue
                    passed, reason = CutoffFilter.validate(pub_at, parsed_cutoff, policy="strict_exclude")
                    if not passed or reason == "EXCLUDED_BY_CUTOFF":
                        issues.append({
                            "type": "cutoff_violation",
                            "severity": "CRITICAL",
                            "description": f"Důkaz ID {eid} s datem {pub_at} překračuje data_cutoff_at ({parsed_cutoff.isoformat()})",
                            "evidence_ids": [eid] if eid else [],
                            "requires_research": True
                        })

                fresh = FreshnessChecker.calculate_freshness(
                    pub_at,
                    data_type=data_type_for_predicate(c.get("predicate")),
                    reference_at=parsed_cutoff if (cutoff_valid and parsed_cutoff) else None,
                )
                if fresh["freshness_score"] < 0.3:
                        issues.append({
                            "type": "stale_evidence",
                            # Historical team facts can legitimately be older
                            # than the match. Freshness is important for the
                            # audit report, but alone must not trigger another
                            # expensive research cycle and hide the score tip.
                            "severity": "WARNING",
                            "description": f"Důkaz ID {eid} je zastaralý ({fresh['age_hours']}h starý)",
                            "evidence_ids": [eid] if eid else [],
                            "requires_research": False
                        })

        # 3. Conflict Audit
        conflicts = ConflictDetector.detect_conflicts(claims)
        issues.extend(conflicts)

        # 4. Statistical & Logical Consistency Audit
        stat_issues = ConsistencyChecker.check_statistical_consistency(statistics, claims, ai_analysis)
        issues.extend(stat_issues)

        # Výpočet skóre kvality podkladů. MEDIUM nálezy stejného typu se počítají nejvýše do 0,25
        # (běh M594: 20 bezdatých důkazů × 0,05 srazilo skóre na 0,0 a pipeline skončila UNRESOLVED);
        # nálezy samotné se nesnižují a CRITICAL/HIGH se nelimitují.
        score = 1.0
        medium_by_type: Dict[str, float] = {}
        for issue in issues:
            sev = issue.get("severity")
            if sev == "CRITICAL":
                score -= 0.3
            elif sev == "HIGH":
                score -= 0.15
            elif sev == "MEDIUM":
                key = str(issue.get("type"))
                medium_by_type[key] = medium_by_type.get(key, 0.0) + 0.05
        score -= sum(min(0.25, v) for v in medium_by_type.values())
        score = max(0.0, round(score, 2))

        # Tvorba výzkumných úloh
        research_jobs = RepairQueue.generate_research_jobs(match_id, issues)

        has_critical_issue = any(iss.get("severity") == "CRITICAL" for iss in issues)

        if not cutoff_valid:
            status = "UNRESOLVED"
            research_jobs = []
        elif current_cycle >= max_cycles and len(research_jobs) > 0:
            status = "UNRESOLVED"
        elif len(research_jobs) > 0:
            status = "RESEARCH_REQUIRED"
        elif has_critical_issue:
            status = "UNRESOLVED"
        else:
            status = "AUDIT_COMPLETE"

        # Volitelný LLM cross-check (bod Audit/LLM vrstva) — fail-open: vkládá se
        # až za výpočet score/statusu/research_jobs, takž nemůže ovlivnit rozhodnutí
        # pipeline; jen obohatí issues o WARNING nálezy silnějšího modelu.
        issues.extend(self._llm_crosscheck_issues(ai_analysis, claims, statistics))

        # Zápis do DB
        self._save_to_db(run_id, match_id, ai_run_id, score, status, issues, pipeline_run_id=pipeline_run_id)

        result = {
            "run_id": run_id,
            "pipeline_run_id": pipeline_run_id,
            "match_id": match_id,
            "ai_run_id": ai_run_id,
            "audit_score": score,
            "status": status,
            "issues": issues,
            "research_jobs": research_jobs,
            "current_cycle": current_cycle,
            "max_cycles": max_cycles
        }

        # Logování do JSON souboru (pokud složka existuje)
        try:
            log_file = self.log_dir / f"audit_{run_id}.json"
            with open(log_file, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, ensure_ascii=False)
        except Exception as log_err:
            logger.warning(f"Could not write audit log file: {log_err}")

        return result

    @staticmethod
    def _build_llm_crosscheck_prompt(ai_analysis: Dict[str, Any], claims: List[Dict[str, Any]],
                                     statistics: Dict[str, Any]) -> str:
        """Kompaktní prompt pro LLM cross-check závěru proti claims (jen texty
        potřebné pro kontrolu podložení, bez plného research kontextu)."""
        payload = {
            "ai_conclusion": ai_analysis.get("conclusion"),
            "key_factors": [
                {"factor": f.get("factor"), "evidence_ids": f.get("evidence_ids")}
                for f in (ai_analysis.get("key_factors") or []) if isinstance(f, dict)
            ],
            "model_tip": ((statistics or {}).get("prediction") or {}).get("tip"),
            "claims": [
                {
                    "claim_id": c.get("claim_id"),
                    "statement": " | ".join(str(c.get(k) or "") for k in ("subject", "predicate", "object")),
                    "evidence": [
                        str(ev.get("text_fragment") or "")[:200]
                        for ev in (c.get("evidence") or [])[:4]
                    ],
                }
                for c in claims[:40]
            ],
        }
        return (
            "Jsi adversariální auditor fotbalových analýz. Dostaneš závěr AI analýzy, její "
            "klíčové faktory, tip statistického modelu a claims s evidence texty. Najdi VŝECHNA "
            "výroky v závěru/faktorech, které: (1) nejsou podloženy žádným claimem ani evidencí "
            "(halucinace), nebo (2) odporují evidenci, nebo (3) odporují tipu modelu. Maximálně 5 "
            "nálezů, jen konkrétní a ověřitelné. VraŨ VÝHRADNĚ JSON: "
            '{"issues": [{"description": "(\u010desky, max 2 v\u011bty)", "evidence_ids": [<claim_id/ evidence_id int>]}]}. '
            'Pokud je v\u0161e podlo\u017eeno, vra\u0165 {"issues": []}.\n\n'
            + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )

    def _llm_crosscheck_issues(self, ai_analysis: Dict[str, Any], claims: List[Dict[str, Any]],
                               statistics: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Volitelný LLM cross-check (FAE_AUDIT_LLM=1, default vypnuto): silnější vzdálený
        model (default NVIDIA NIM, deepseek-ai/deepseek-v3.1) znovu ověří závěr AI proti
        textům claims. Selhání LLM je jen WARNING do logu — nikdy nemění score/status."""
        if os.getenv("FAE_AUDIT_LLM", "").strip().lower() not in ("1", "true", "yes"):
            return []
        if (ai_analysis or {}).get("status") == "insufficient_data" or (ai_analysis or {}).get("composition"):
            return []  # není co cross-checkovat (deterministický/insufficient závěr)

        client = self._llm_client
        if client is None:
            api_key = os.getenv("NVIDIA_API_KEY", "").strip()
            if not api_key:
                logger.warning("FAE_AUDIT_LLM zapnuto, ale chybí NVIDIA_API_KEY — LLM cross-check přeskočen.")
                return []
            client = RemoteLLMClient(
                api_key=api_key,
                base_url=os.getenv("FAE_REMOTE_LLM_URL", PROVIDER_DEFAULTS["nvidia"]["base_url"]),
                model=os.getenv("FAE_REMOTE_LLM_MODEL", PROVIDER_DEFAULTS["nvidia"]["model"]),
                timeout=float(os.getenv("FAE_REMOTE_LLM_TIMEOUT", "120")),
                max_retries=1,
            )

        try:
            raw = client.generate(self._build_llm_crosscheck_prompt(ai_analysis, claims, statistics), require_json=True)
        except (RuntimeError, ValueError) as exc:
            logger.warning("LLM audit cross-check selhal (fail-open): %s", str(exc)[:200])
            return []

        try:
            data = json.loads(extract_json_payload(raw))
            found = data.get("issues") if isinstance(data, dict) else None
        except Exception as exc:
            logger.warning("LLM audit cross-check vrátil neparsovatelný výstup (fail-open): %s", exc)
            return []
        if not isinstance(found, list):
            return []

        issues: List[Dict[str, Any]] = []
        for item in found[:5]:
            desc = str((item or {}).get("description") or "").strip()
            if not desc:
                continue
            ev_ids = [int(e) for e in ((item or {}).get("evidence_ids") or []) if isinstance(e, int)][:10]
            issues.append({
                "type": "llm_crosscheck",
                "severity": "WARNING",
                "description": f"LLM cross-check: {desc}",
                "evidence_ids": ev_ids,
                "requires_research": False,
            })
        return issues

    def _save_to_db(self, run_id: str, match_id: int, ai_run_id: str, score: float, status: str,
                    issues: List[Dict[str, Any]], pipeline_run_id: Optional[str] = None):
        conn = sqlite3.connect(self.db_path)
        try:
            cursor = conn.cursor()

            # audit_runs.run_id = run pipeline (podle něj API hledá nálezy); audit_id = id tohoto auditu.
            cursor.execute(
                "INSERT INTO audit_runs (audit_id, run_id, match_id, ai_run_id, audit_score, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, pipeline_run_id or run_id, match_id, ai_run_id, score, status, datetime.now(timezone.utc).isoformat())
            )
            audit_run_pk = cursor.lastrowid

            for issue in issues:
                cursor.execute(
                    "INSERT INTO audit_issues (audit_run_id, issue_type, severity, description, requires_research, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        audit_run_pk,
                        issue["type"],
                        issue["severity"],
                        issue["description"],
                        1 if issue.get("requires_research") else 0,
                        datetime.now(timezone.utc).isoformat()
                    )
                )
                issue_pk = cursor.lastrowid

                for eid in issue.get("evidence_ids", []):
                    cursor.execute("INSERT OR IGNORE INTO audit_issue_evidence (audit_issue_id, evidence_id) VALUES (?, ?)", (issue_pk, eid))
                for cid in issue.get("claim_ids", []):
                    cursor.execute("INSERT OR IGNORE INTO audit_issue_claims (audit_issue_id, claim_id) VALUES (?, ?)", (issue_pk, cid))

            conn.commit()
        finally:
            conn.close()
