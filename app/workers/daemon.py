import logging
import os
import time
import threading
from typing import Callable, Dict, Any, Optional

from app.jobs.queue import JobQueue
from app.jobs.models import JobStatus
from app.orchestrator.policies import ResearchPolicy
from app.orchestrator.recovery import PipelineRecovery
from app.workers.ai_worker import AIWorker
from app.workers.audit_worker import AuditWorker
from app.workers.crawler_worker import CrawlerWorker
from app.workers.research_worker import ResearchWorker
from app.workers.search_worker import SearchWorker
from app.workers.statistics_worker import StatisticsWorker

logger = logging.getLogger(__name__)

# Běh 142 (11. 12. 2026): CLAIMED job uvízne déle než worker_timeout, pokud proces
# zemře, protože recovery (`PipelineRecovery.recover_dead_workers_and_jobs`) volal jen
# orchestrátor v `tick()`. V nasazení jen s workery (scripts/run_worker.py) nikdo recovery
# nespustil — job zůstal CLAIMED i po restartu. Worker proto recovery pustí sám při startu
# a pak periodicky (RECOVERY_INTERVAL_S).
RECOVERY_INTERVAL_S = 60.0


class HeartbeatThread(threading.Thread):
    def __init__(self, queue: JobQueue, worker_id: str, job_id: str, interval: float = 15.0):
        super().__init__(daemon=True)
        self.queue = queue
        self.worker_id = worker_id
        self.job_id = job_id
        self.interval = interval
        self.stop_event = threading.Event()

    def run(self):
        while not self.stop_event.is_set():
            self.stop_event.wait(self.interval)
            if not self.stop_event.is_set():
                try:
                    self.queue.store.heartbeat(self.worker_id, self.job_id)
                except Exception as e:
                    logger.warning("Heartbeat thread failed for job %s: %s", self.job_id, e)

    def stop(self):
        self.stop_event.set()


class WorkerDaemon:
    """Pull-based worker shared by Notebook and Note 9.

    A worker asks the database for work instead of receiving pushed tasks. This
    makes temporary device disconnects safe and allows capabilities to differ
    between devices.
    """

    HANDLERS: Dict[str, Callable] = {
        "RESEARCH": ResearchWorker.execute,
        "SEARCH": SearchWorker.execute,
        "CRAWL": CrawlerWorker.execute,
        "STATISTICS": StatisticsWorker.execute,
        "AI_ANALYSIS": AIWorker.execute,
        "AUDIT": AuditWorker.execute,
    }

    def __init__(self, worker_id: str, capabilities: list[str], db_path: str = "database/football.db", poll_interval: float = 2.0):
        self.worker_id = worker_id
        self.capabilities = sorted(set(capabilities))
        self.queue = JobQueue(db_path)
        self.poll_interval = poll_interval
        self.running = True
        self.recovery = PipelineRecovery(db_path=db_path, timeout_seconds=self._worker_timeout_seconds())
        self._last_recovery = 0.0
        self.queue.store.register_worker(worker_id, self.capabilities, metadata={"pid": os.getpid()})

    @staticmethod
    def _worker_timeout_seconds() -> int:
        """Hlídka heartbeatu z config/pipeline.yaml (orchestrator.worker_timeout, výchozí 300 s)."""
        try:
            import yaml
            from pathlib import Path
            cfg = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "pipeline.yaml").read_text(encoding="utf-8")) or {}
            return max(30, int(cfg["orchestrator"]["worker_timeout"]))
        except Exception:
            return 300

    def maybe_recover(self) -> None:
        """Uvolní CLAIMED/RUNNING joby mrtvých workerů (heartbeat starũí než worker_timeout).

        Běh 142: bez tohoto volání v daemonu zůstal job CLAIMED navždy — recovery dříve
        běžela jen v orchestrátorovém `tick()`, který v worker-only nasazení nikdo netočí.
        """
        now = time.monotonic()
        # Defenzivně: některé testy konstruují WorkerDaemon bez __init__ (falešné závislosti).
        if now - getattr(self, "_last_recovery", 0.0) < RECOVERY_INTERVAL_S:
            return
        self._last_recovery = now
        recovery = getattr(self, "recovery", None)
        if recovery is None:
            return
        try:
            recovered = recovery.recover_dead_workers_and_jobs()
            if recovered:
                logger.warning("Recovery uvolnila %d opuštěných jobů (heartbeat timeout).", recovered)
        except Exception as exc:
            logger.warning("Recovery selhala: %s", exc)

    def run_once(self) -> bool:
        self.maybe_recover()
        job = self.queue.claim_job(self.worker_id, self.capabilities)
        if not job:
            self.queue.store.heartbeat(self.worker_id)
            return False

        job_id = job["job_id"]
        handler = self.HANDLERS.get(job["job_type"])
        if handler is None:
            _finish(JobStatus.FAILED, error=f"No handler for job type {job['job_type']}", worker_id=self.worker_id)
            return True

        hb_thread = HeartbeatThread(self.queue, self.worker_id, job_id, interval=15.0)
        hb_thread.start()

        # TODO bod 53: jednotný INFO log o každém terminálním přechodu jobu
        # (dříve se o uzavření jobu nic nelogovalo a ACCEPTED_NO_RESULT/FAILED
        # nebylo možné v dlouhém běhu dohledat).
        _db_status: Optional[JobStatus] = None

        def _finish(status: JobStatus, **kw: Any) -> bool:
            nonlocal _db_status
            _db_status = status
            return self.queue.update_job_status(job_id, status, **kw)

        try:
            self.queue.store.heartbeat(self.worker_id, job_id)
            result = handler(job["payload"])

            res_status = None
            if isinstance(result, dict):
                res_status = str(result.get("status") or "").upper()

            # Striktní mapování stavů
            prior_prediction = isinstance(result, dict) and bool(
                result.get("prediction", {}).get("factors", {}).get("prior_only")
            )
            stored_result = result
            if res_status == "INSUFFICIENT_DATA" and prior_prediction:
                stored_result = {**result, "status": "COMPLETED_WITH_PRIOR"}
            # Statistical exact-score prediction is independent of Ollama.
            # Keep the explicit AI fallback in result_json, but let audit and
            # finalization continue so users still receive the prediction.
            if res_status == "INSUFFICIENT_DATA" and job["job_type"] == "AI_ANALYSIS":
                stored_result = {**result, "job_outcome": "COMPLETED_WITHOUT_AI"}
            # Běh M976_c93f: doména, která po správném filtrování nenašla nic (NO_RESULT/PARTIAL), není selhání jobu.
            # Volitelný (nepovinný) research job se uzavře jako SUCCESS a výsledek zachová `status` i `job_outcome`;
            # povinný job (`required`) zůstává FAILED. `FAE_RESEARCH_NO_RESULT_IS_FAILURE=1` vrátí staré chování.
            research_empty_ok = (
                job["job_type"] == "RESEARCH"
                and res_status in ("NO_RESULT", "PARTIAL")
                and (
                    not bool((job.get("payload") or {}).get("required"))
                    or (res_status == "NO_RESULT" and str((job.get("payload") or {}).get("domain") or "")
                        in ResearchPolicy.NO_RESULT_ACCEPTED_DOMAINS)
                )
                and os.getenv("FAE_RESEARCH_NO_RESULT_IS_FAILURE", "0").strip() != "1"
            )
            if research_empty_ok:
                stored_result = {**result, "job_outcome": f"ACCEPTED_{res_status}"}
            if research_empty_ok or res_status in ("SUCCESS", "COMPLETED", "COMPLETE", "RESOLVED", "AUDIT_COMPLETE", "RESEARCH_REQUIRED", "UNRESOLVED", "CONFLICTED") or (
                res_status == "INSUFFICIENT_DATA" and prior_prediction
            ) or (res_status == "INSUFFICIENT_DATA" and job["job_type"] == "AI_ANALYSIS"):
                self.queue.update_job_status(job_id, JobStatus.SUCCESS, result=stored_result, worker_id=self.worker_id)
                if _db_status is None:
                    _db_status = JobStatus.SUCCESS
            elif res_status in ("PARTIAL", "NO_RESULT", "INSUFFICIENT_DATA"):
                error_msg = result.get("error") or f"Job produced non-successful outcome status: {res_status}"
                # TODO bod 8: technicky podmíněný důvod (retriable=True, např. EMPTY_SEARCH/ENGINE_OUTAGE/
                # SOURCE_FETCH_ERROR) se opakuje přes omezený job retry (backoff v jobs.store.finish);
                # obsahové důvody (FILTERED_OUT, SOURCE_POLICY, PARSE_ERROR, INSUFFICIENT_EVIDENCE,
                # LEGITIMATE_NOT_FOUND) zůstávají FAILED bez opakování.
                if result.get("retriable") is True:
                    _finish(JobStatus.RETRY, result=result, error=error_msg, worker_id=self.worker_id)
                else:
                    _finish(JobStatus.FAILED, result=result, error=error_msg, worker_id=self.worker_id, force_fail=True)
            elif res_status == "RETRY":
                err_msg = result.get("error") or "Job handler requested retry"
                _finish(JobStatus.RETRY, result=result, error=str(err_msg), worker_id=self.worker_id)
            elif res_status in ("FAILED", "ERROR"):
                err_msg = result.get("error") or f"Job handler returned status {res_status}"
                force_fail = result.get("fatal") is True or result.get("retriable") is False or result.get("force_fail") is True
                if result.get("retriable") is True:
                    _finish(JobStatus.RETRY, result=result, error=str(err_msg), worker_id=self.worker_id)
                else:
                    _finish(JobStatus.FAILED, result=result, error=str(err_msg), worker_id=self.worker_id, force_fail=force_fail)
            else:
                err_msg = f"Job produced unknown or invalid status: {res_status}"
                _finish(JobStatus.FAILED, result=result, error=err_msg, worker_id=self.worker_id, force_fail=True)

            # TODO bod 53: strukturovaný lifecycle log každého uzavřeného jobu
            # (INFO pro provoz; detaily filtrů zůstávají v result_json, na DEBUG).
            _res_dict = result if isinstance(result, dict) else {}
            _stored_dict = stored_result if isinstance(stored_result, dict) else {}
            logger.info(
                "JOB_DONE worker=%s job=%s type=%s db_status=%s engine_status=%s reason=%s outcome=%s",
                self.worker_id, job_id, job["job_type"],
                getattr(_db_status, "value", _db_status) or "UNKNOWN",
                res_status or "-",
                str(_res_dict.get("reason_code") or "-") if _res_dict else "-",
                str(_stored_dict.get("job_outcome") or "-") if _stored_dict else "-",
            )
        except Exception as exc:
            logger.exception("Worker %s failed job %s", self.worker_id, job_id)
            is_transient = isinstance(exc, (OSError, ConnectionError, TimeoutError)) or any(p in type(exc).__name__.lower() for p in ("http", "connect", "timeout", "request"))
            try:
                self.queue.update_job_status(job_id, JobStatus.FAILED if not is_transient else JobStatus.RETRY, error=str(exc), worker_id=self.worker_id, force_fail=not is_transient)
            except KeyError:
                logger.warning("Job %s zmizel z DB (smazán zápas/běh během zpracování) – výsledek zahozen.", job_id)
        finally:
            hb_thread.stop()

        # Autonomní posun pipeline po terminálním jobu
        run_id = None
        with self.queue.store.connect() as conn:
            row = conn.execute("SELECT run_id FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row and row["run_id"]:
                run_id = row["run_id"]

        if run_id:
            try:
                from app.orchestrator.orchestrator import MasterOrchestrator
                master = MasterOrchestrator(db_path=self.queue.store.db_path)
                master.advance_run(run_id)
            except Exception as e:
                logger.warning("Failed to advance pipeline for run %s: %s", run_id, e)

        return True

    def run_forever(self) -> None:
        logger.info("Worker %s started with capabilities=%s", self.worker_id, self.capabilities)
        try:
            while self.running:
                worked = self.run_once()
                if not worked:
                    time.sleep(self.poll_interval)
        finally:
            self.queue.store.heartbeat(self.worker_id)
            with self.queue.store.connect() as conn:
                conn.execute("UPDATE workers SET status='OFFLINE', current_job_id=NULL WHERE worker_id=?", (self.worker_id,))

    def stop(self) -> None:
        self.running = False
