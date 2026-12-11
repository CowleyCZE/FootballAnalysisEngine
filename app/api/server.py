from collections import defaultdict, deque
from datetime import datetime, timezone
import hmac
import json
import logging
import os
import sqlite3
import threading
import time
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException, Header, Depends, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.database.config import get_db_path
from app.orchestrator.orchestrator import MasterOrchestrator, MatchOrchestrator
from app.orchestrator.models import AnalysisRequest
from app.orchestrator.match_resolver import parse_to_utc
from app.search.engine import SearchEngine
from app.search.models import QuerySpec
from app.search.searxng_client import SearXNGClient
from app.jobs.queue import JobQueue
from app.ai.context_builder import ContextBuilder


app = FastAPI(
    title="Football Analysis Engine",
    version="0.2.0",
)

logger = logging.getLogger(__name__)


def _configure_cors(target_app, origins: List[str]) -> None:
    """TODO bod 41: volitelný CORS allowlist (env FAE_API_CORS_ORIGINS, čárkou
    oddělené origins). Defaultně prázdné = bez CORS hlaviček (jen same-origin),
    což je bezpečné pro LAN i veřejný provoz za reverse proxy."""
    if not origins:
        return
    from fastapi.middleware.cors import CORSMiddleware

    target_app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in origins if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["X-Worker-Token", "Content-Type"],
    )


_configure_cors(app, (os.getenv("FAE_API_CORS_ORIGINS") or "").split(","))

# TODO bod 41: jednoduchý in-memory rate limit na /api/analysis/start (bez nové
# závislosti). Default: 10 startů za 60 s na IP; env FAE_API_RATE_LIMIT /
# FAE_API_RATE_WINDOW_S. chrání před zneužitím i proti náhodné smyčce klienta.
_RATE_LIMIT_LOCK = threading.Lock()
_RATE_LIMIT_WINDOW_S = max(1.0, float(os.getenv("FAE_API_RATE_WINDOW_S", "60")))
_RATE_LIMIT_MAX = max(1, int(os.getenv("FAE_API_RATE_LIMIT", "10")))
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)


def _check_rate_limit(key: str) -> bool:
    moment = time.monotonic()
    with _RATE_LIMIT_LOCK:
        bucket = _RATE_BUCKETS[key]
        while bucket and moment - bucket[0] > _RATE_LIMIT_WINDOW_S:
            bucket.popleft()
        if len(bucket) >= _RATE_LIMIT_MAX:
            return False
        bucket.append(moment)
        return True


def _reset_rate_limits() -> None:
    with _RATE_LIMIT_LOCK:
        _RATE_BUCKETS.clear()

# TODO bod 33: sjednot strukturované error odpovědi místo generických 500.
# Každý endpoint nyní implicitně zachytí sqlite3.Error (503, DB_ERROR — worker
# ví, že jde o přechodový problém DB) a ValueError (400, INVALID_INPUT —
# neplatný vstup bez bezpečnostní relevance). HTTPException zůstává beze změny.


@app.exception_handler(sqlite3.Error)
async def _sqlite_error_handler(request: Request, exc: sqlite3.Error):
    logger.exception("DB error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=503,
        content={"error": f"Database error: {exc}", "code": "DB_ERROR"},
    )


@app.exception_handler(ValueError)
async def _value_error_handler(request: Request, exc: ValueError):
    logger.warning("Invalid input on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=400,
        content={"error": str(exc), "code": "INVALID_INPUT"},
    )


DB_PATH = get_db_path()

# Výchozí token ze šablony; server ho nikdy nepřijme (bod 11.1).
PLACEHOLDER_TOKEN = "change-this-secure-token-in-production"


def _connect_db(row_factory: Any = None) -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    # journal_mode = WAL je perzistovaný při inicializaci DB (app.database.schema);
    # zde zůstává jen busy_timeout, aby čtecí GET požadavky neblokovaly write lockem.
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    if row_factory is not None:
        conn.row_factory = row_factory
    return conn


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def verify_api_auth(
    x_worker_token: Optional[str] = Header(None, alias="X-Worker-Token"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
):
    expected_token = os.getenv("WORKER_API_TOKEN") or os.getenv("API_SECRET_TOKEN")
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API token authentication is not configured on the server. Access blocked for security.",
        )

    if hmac.compare_digest(str(expected_token), PLACEHOLDER_TOKEN):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API token is the insecure default value. Run ./init.sh (generates a random token) and restart.",
        )

    provided_token = x_worker_token
    if not provided_token and authorization and authorization.lower().startswith("bearer "):
        provided_token = authorization[7:].strip()

    if not provided_token or not hmac.compare_digest(str(provided_token), str(expected_token)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing worker API token",
        )
    return True


class AnalysisStartRequest(BaseModel):
    match_id: Optional[int] = None
    home_team: Optional[str] = None
    away_team: Optional[str] = None
    competition: Optional[str] = None
    scheduled_at: Optional[str] = None
    data_cutoff_at: Optional[str] = None
    timezone: str = "Europe/Prague"
    priority: int = 50


class SearchInternalRequest(BaseModel):
    query: str
    language: str = "en"
    priority: int = 50
    time_range: Optional[str] = None
    reason: str = ""
    team: str = ""
    topic_terms: List[str] = Field(default_factory=list)
    data_cutoff_at: Optional[str] = None


class WorkerRegistration(BaseModel):
    worker_id: str
    worker_name: str = "worker"
    worker_version: str = "1.0.0"
    capabilities: List[str] = Field(default_factory=list)


class WorkerHeartbeat(BaseModel):
    worker_id: str
    status: str = "online"


class JobClaimRequest(BaseModel):
    worker_id: str
    capabilities: List[str] = Field(default_factory=lambda: ["generic"])


class JobResult(BaseModel):
    worker_id: str
    status: str
    result: Optional[Any] = None
    result_json: Optional[Any] = None
    error: Optional[str] = None


@app.get("/")
def root():
    return {
        "system": "Football Analysis Engine",
        "status": "online",
        "version": "0.2.0",
    }


@app.get("/health")
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "timestamp": now(),
    }


@app.get("/api/worker/heartbeat")
def notebook_worker_heartbeat():
    return {
        "status": "online",
        "worker": "notebook",
        "timestamp": now(),
    }


def _searxng_timeout(default: float = 30.0) -> float:
    try:
        value = float(os.getenv("SEARXNG_TIMEOUT", str(default)))
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


@app.post("/api/internal/search", dependencies=[Depends(verify_api_auth)])
async def internal_search(req: SearchInternalRequest):
    """Interní vyhledávací proxy endpoint pro odlehčené Note 9 workery."""
    client = SearXNGClient(
        base_url=os.getenv("SEARXNG_URL") or None,
        timeout=_searxng_timeout(),
    )
    engine = SearchEngine(client=client)
    spec = QuerySpec(
        query=req.query,
        language=req.language,
        priority=req.priority,
        time_range=req.time_range,
        reason=req.reason,
    )
    try:
        cutoff = datetime.fromisoformat(req.data_cutoff_at.replace("Z", "+00:00")) if req.data_cutoff_at else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid data_cutoff_at ISO timestamp")
    results = await engine.search(
        query=spec,
        team=req.team,
        topic_terms=req.topic_terms,
        data_cutoff_at=cutoff,
    )
    serialized = [
        {
            "title": r.title,
            "url": r.url,
            "snippet": r.content,
            "content": r.content,
            "engine": r.engine,
            "publishedDate": r.published_at,
            "published_at": r.published_at,
            "score": r.score,
            "relevance": r.relevance,
            "source_type": r.source_type,
            "retrieved_at": r.retrieved_at,
        }
        for r in results
    ]
    diag_dict = None
    if engine.last_diagnostics:
        diag_dict = {
            "raw_count": engine.last_diagnostics.raw_count,
            "normalized_count": engine.last_diagnostics.normalized_count,
            "dedup_count": engine.last_diagnostics.dedup_count,
            "sport_filtered_count": engine.last_diagnostics.sport_filtered_count,
            "cutoff_filtered_count": engine.last_diagnostics.cutoff_filtered_count,
            "identity_filtered_count": engine.last_diagnostics.identity_filtered_count,
            "final_count": engine.last_diagnostics.final_count,
            "unresponsive_engines": engine.last_diagnostics.unresponsive_engines or [],
            "engine_errors": engine.last_diagnostics.engine_errors or [],
            "engines_used": engine.last_diagnostics.engines_used,
            "drop_reasons": engine.last_diagnostics.drop_reasons,
        }
    return {
        "status": "COMPLETED",
        "query": req.query,
        "results": serialized,
        "result_count": len(serialized),
        "diagnostics": diag_dict,
        "source": "notebook_proxy",
    }


@app.post("/api/analysis/start", dependencies=[Depends(verify_api_auth)])
def start_analysis(req: AnalysisStartRequest):
    if not _check_rate_limit("analysis_start"):
        raise HTTPException(
            status_code=429,
            detail={"error": f"Rate limit exceeded (max {_RATE_LIMIT_MAX} starts per {_RATE_LIMIT_WINDOW_S:g} s).", "code": "RATE_LIMITED"},
        )
    cutoff_dt = None
    if req.data_cutoff_at:
        try:
            cutoff_dt = parse_to_utc(req.data_cutoff_at, req.timezone)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid data_cutoff_at ISO timestamp")
    if cutoff_dt is None:
        cutoff_dt = datetime.now(timezone.utc)  # default: everything known up to now

    if req.match_id is not None:
        master = MasterOrchestrator(db_path=DB_PATH)
        try:
            run_id = master.start_pipeline(req.match_id, data_cutoff_at=cutoff_dt)
            return {
                "status": "started",
                "run_id": run_id,
                "match_id": req.match_id,
            }
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))

    if req.home_team and req.away_team and req.scheduled_at:
        if not req.home_team.strip() or not req.away_team.strip() or not (req.competition and req.competition.strip()):
            raise HTTPException(status_code=400, detail="home_team, away_team, and competition must be non-empty strings.")
        try:
            scheduled_dt = parse_to_utc(req.scheduled_at, req.timezone)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid scheduled_at timestamp: {e}")

        analysis_req = AnalysisRequest(
            home_team=req.home_team.strip(),
            away_team=req.away_team.strip(),
            competition=req.competition.strip(),
            scheduled_at=scheduled_dt,
            timezone=req.timezone,
            priority=req.priority,
            data_cutoff_at=cutoff_dt,
        )
        orchestrator = MatchOrchestrator(db_path=DB_PATH)
        try:
            result = orchestrator.start_analysis_run(analysis_req)
            return result
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    raise HTTPException(status_code=400, detail="Must provide either match_id or (home_team, away_team, competition, scheduled_at)")


@app.get("/api/analysis/{run_id}", dependencies=[Depends(verify_api_auth)])
def get_analysis_status(run_id: str):
    conn = _connect_db(sqlite3.Row)
    try:
        run = conn.execute("SELECT * FROM pipeline_runs WHERE run_id = ?", (run_id,)).fetchone()
        if not run:
            run_base = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if not run_base:
                raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
            return {
                "run_id": run_id,
                "status": run_base["status"],
                "started_at": run_base["started_at"],
                "finished_at": run_base["finished_at"],
            }

        jobs = conn.execute("SELECT job_id, job_type, status, attempts, error_text, created_at, finished_at FROM jobs WHERE run_id = ?", (run_id,)).fetchall()
        jobs_list = [dict(j) for j in jobs]
        summary = MasterOrchestrator(db_path=DB_PATH).build_run_summary(run_id)

        return {
            "run_id": run_id,
            "match_id": run["match_id"],
            "state": run["state"],
            "cycle": run["cycle"],
            "max_cycles": run["max_cycles"],
            "started_at": run["started_at"],
            "updated_at": run["updated_at"],
            "finished_at": run["finished_at"],
            "jobs_count": len(jobs_list),
            "jobs": jobs_list,
            "summary": summary,
        }
    finally:
        conn.close()


@app.get("/api/analysis/{run_id}/result", dependencies=[Depends(verify_api_auth)])
def get_analysis_result(run_id: str, include_historical: bool = False):
    """Vrátí finální analytický výsledek s kompletní dohledatelností (claims, evidence, cutoff, audit).

    Standardně filtruje výhradně podle c.run_id = ?. Pokud je include_historical=True, přimíchává i
    historické claims ze stejného match_id označené s příznakem archived=True.
    """
    conn = _connect_db(sqlite3.Row)
    try:
        run = conn.execute("SELECT * FROM pipeline_runs WHERE run_id = ?", (run_id,)).fetchone()
        if not run:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

        match_id = run["match_id"]
        run_base = conn.execute("SELECT id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        run_db_id = run_base["id"] if run_base else None

        data_cutoff_at = run["data_cutoff_at"] if "data_cutoff_at" in run.keys() and run["data_cutoff_at"] else None

        claims = []
        if run_db_id:
            if include_historical:
                claim_rows = conn.execute("""
                    SELECT c.id, c.run_id, c.claim_text, c.claim_type, c.normalized_claim, c.status, c.confidence, c.valid_from
                    FROM claims c
                    WHERE c.run_id = ? OR c.match_id = ?
                """, (run_db_id, match_id)).fetchall()
            else:
                claim_rows = conn.execute("""
                    SELECT c.id, c.run_id, c.claim_text, c.claim_type, c.normalized_claim, c.status, c.confidence, c.valid_from
                    FROM claims c
                    WHERE c.run_id = ?
                """, (run_db_id,)).fetchall()

            # Všechny důkazy načteny jedním dotazem (místo N+1 per claim) a seskupeny v Pythonu.
            evidence_by_claim: Dict[int, List[Dict[str, Any]]] = {}
            if claim_rows:
                claim_ids = [cr["id"] for cr in claim_rows]
                placeholders = ",".join("?" for _ in claim_ids)
                ev_all = conn.execute(f"""
                    SELECT ce.claim_id, e.quoted_text, e.extracted_value, d.url as source_url, d.published_at, d.canonical_url
                    FROM claim_evidence ce
                    JOIN evidence e ON e.id = ce.evidence_id
                    JOIN documents d ON d.id = e.document_id
                    WHERE ce.claim_id IN ({placeholders})
                """, claim_ids).fetchall()
                for ev in ev_all:
                    evidence_by_claim.setdefault(ev["claim_id"], []).append({k: ev[k] for k in ev.keys() if k != "claim_id"})

            for cr in claim_rows:
                is_archived = (cr["run_id"] != run_db_id)
                claims.append({
                    "claim_id": cr["id"],
                    "claim_text": cr["claim_text"],
                    "claim_type": cr["claim_type"],
                    "normalized_claim": cr["normalized_claim"],
                    "status": cr["status"],
                    "confidence": cr["confidence"],
                    "valid_from": cr["valid_from"],
                    "archived": is_archived,
                    "evidence": evidence_by_claim.get(cr["id"], []),
                })

        ai_job = conn.execute("SELECT result_json FROM jobs WHERE run_id = ? AND job_type = 'AI_ANALYSIS' AND status = 'SUCCESS' ORDER BY id DESC LIMIT 1", (run_id,)).fetchone()
        audit_job = conn.execute("SELECT result_json FROM jobs WHERE run_id = ? AND job_type = 'AUDIT' AND status = 'SUCCESS' ORDER BY id DESC LIMIT 1", (run_id,)).fetchone()

        ai_res = json.loads(ai_job["result_json"]) if ai_job and ai_job["result_json"] else None
        audit_res = json.loads(audit_job["result_json"]) if audit_job and audit_job["result_json"] else None

        # Nálezy posledního auditu tohoto běhu (audit_runs.run_id = pipeline run_id).
        audit_issues = conn.execute("SELECT rule_name, issue_type, severity, message, description FROM audit_issues WHERE audit_run_id = (SELECT id FROM audit_runs WHERE run_id = ? ORDER BY id DESC LIMIT 1)", (run_id,)).fetchall()

        warnings = []
        if audit_res and isinstance(audit_res, dict) and audit_res.get("warnings"):
            warnings.extend(audit_res.get("warnings"))

        is_unresolved = (run["state"] == "UNRESOLVED")
        missing_cutoff = (not data_cutoff_at or str(data_cutoff_at).strip() == "")
        missing_required_audit = (audit_res is None or audit_res.get("status") not in ("AUDIT_COMPLETE", "PASS", "OK", "COMPLETED"))
        not_completed = (run["state"] != "COMPLETED")

        if is_unresolved or missing_cutoff or missing_required_audit or not_completed:
            err_msg = run["error_text"] if "error_text" in run.keys() and run["error_text"] else "insufficient data or audit failed"
            warnings.append(f"Pipeline finished in state {run['state']} or unverified audit: {err_msg}")
            if ai_res and isinstance(ai_res, dict):
                ai_res = dict(ai_res)
                ai_res["status"] = "insufficient_data"
                ai_res["conclusion"] = f"AI analýzu nelze prezentovat jako úspěšnou: {err_msg}"
                ai_res["home_team_analysis"] = None
                ai_res["away_team_analysis"] = None

        research_jobs = conn.execute("SELECT job_type, status, result_json, error_text FROM jobs WHERE run_id = ? AND job_type = 'RESEARCH'", (run_id,)).fetchall()
        research_diagnostics = []
        research_reason_codes = []
        for rj in research_jobs:
            if rj["result_json"]:
                try:
                    res_dict = json.loads(rj["result_json"])
                    if isinstance(res_dict, dict):
                        if res_dict.get("warnings"):
                            research_diagnostics.extend(res_dict.get("warnings"))
                        if res_dict.get("reason_code"):
                            research_reason_codes.append(res_dict["reason_code"])
                except Exception:
                    pass

        return {
            "run_id": run_id,
            "match_id": match_id,
            "state": run["state"],
            "cycle": run["cycle"],
            "data_cutoff_at": data_cutoff_at,
            "claims": claims,
            "claims_count": len(claims),
            # Tip skóre ze statistického modelu (jen predikce tohoto běhu; None, pokud neexistuje).
            "prediction": ContextBuilder(db_path=DB_PATH).load_prediction_from_db(
                match_id, {"run_id": run_id, "data_cutoff_at": data_cutoff_at}, run_db_id, same_run_only=True
            ) or None,
            "ai_analysis": ai_res,
            "audit": audit_res,
            "audit_issues": [dict(iss) for iss in audit_issues],
            "research_diagnostics": research_diagnostics,
            "research_reason_codes": research_reason_codes,
            "warnings": warnings,
            "finished_at": run["finished_at"],
        }
    finally:
        conn.close()


@app.post("/api/workers/register", dependencies=[Depends(verify_api_auth)])
def register_worker(worker: WorkerRegistration):
    queue = JobQueue(db_path=DB_PATH)
    queue.store.register_worker(worker.worker_id, worker.capabilities, worker_type=worker.worker_name)
    return {
        "status": "registered",
        "worker_id": worker.worker_id,
    }


@app.post("/api/workers/heartbeat", dependencies=[Depends(verify_api_auth)])
def worker_heartbeat(data: WorkerHeartbeat):
    queue = JobQueue(db_path=DB_PATH)
    queue.store.heartbeat(data.worker_id)
    return {
        "status": "ok",
        "worker_id": data.worker_id,
        "timestamp": now(),
    }


@app.post("/api/jobs/claim", dependencies=[Depends(verify_api_auth)])
def claim_job(data: JobClaimRequest):
    queue = JobQueue(db_path=DB_PATH)
    job = queue.claim_job(data.worker_id, data.capabilities)
    if not job:
        return {"status": "no_job"}

    return {
        "status": "job_assigned",
        "job": {
            "id": job["job_id"],
            "job_type": job["job_type"],
            "payload": job["payload"],
        }
    }


@app.post("/api/jobs/{job_id}/result", dependencies=[Depends(verify_api_auth)])
def job_result(job_id: str, data: JobResult):
    queue = JobQueue(db_path=DB_PATH)
    conn = _connect_db()
    try:
        job_row = conn.execute("SELECT worker_id, status FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if not job_row:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
        assigned_worker = job_row[0]
        if assigned_worker is not None and assigned_worker != data.worker_id:
            raise HTTPException(status_code=403, detail=f"Job {job_id} was assigned to worker {assigned_worker}, not {data.worker_id}")
        already_finished = job_row[1] in ("SUCCESS", "FAILED")
    finally:
        conn.close()

    if already_finished:
        return {"status": "already_finished", "job_id": job_id}

    status_mapped = data.status.upper()
    res_data = data.result if data.result is not None else data.result_json

    if status_mapped == "SUCCESS":
        transitioned = queue.update_job_status(job_id, "SUCCESS", result=res_data, worker_id=data.worker_id)
    else:
        transitioned = queue.update_job_status(job_id, "FAILED", error=data.error, worker_id=data.worker_id)

    # Autonomní posun pipeline jen při skutečném přechodu do finálního stavu.
    if transitioned:
        run_id = None
        with queue.store.connect() as conn:
            row = conn.execute("SELECT run_id FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row and row["run_id"]:
                run_id = row["run_id"]

        if run_id:
            master = MasterOrchestrator(db_path=DB_PATH)
            master.advance_run(run_id)

    return {"status": "ok", "job_id": job_id}
