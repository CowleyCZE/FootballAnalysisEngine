from __future__ import annotations

import os
import tempfile
import time
from datetime import datetime, timezone
from typing import IO
from typing import Any

import asyncio
import httpx

# Domény, které nikdy nejsou zdrojem fotbalových dat (SearXNG je občas vrátí jako šum).
BLOCKED_DOMAIN_MARKERS = (
    "lewdspot", "freeones", "pornhub", "xvideos", "xnxx", "xhamster", "redtube", "youporn", "onlyfans",
    "four-elements-trainer",
)

# Markery anti-bot/CAPTCHA stránek, které SearXNG (nebo enginy) vrací místo JSON výsledků.
ANTIBOT_BODY_MARKERS = (
    "captcha", "cf-chl", "cf-browser-verification", "cloudflare", "just a moment",
    "attention required", "captcha-delivery", "datadome", "perimeterx", "px-captcha",
)


class SearXNGResponseError(RuntimeError):
    """SearXNG vrátil odpověď, která není očekávaný JSON (např. CAPTCHA/anti-bot stránka).

    Dědí od RuntimeError kvůli zpětné kompatibilitě volajícího kódu; navíc nese
    HTTP status a content-type, aby se blokace enginů dala odlišit od výpadku.
    """

    def __init__(self, message: str, status_code: int = 0, content_type: str = "", antibot: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.content_type = content_type
        self.antibot = antibot


def filter_blocked_results(results: list) -> list:
    kept = []
    for item in results:
        url = str(item.get("url") or "").lower() if isinstance(item, dict) else ""
        if any(marker in url for marker in BLOCKED_DOMAIN_MARKERS):
            continue
        kept.append(item)
    return kept

class SearXNGClient:
    def __init__(self, base_url: str | None = None, timeout: float = 30.0):
        # Keep direct ResearchEngine usage consistent with API/worker clients.
        # SEARXNG_PORT is honored when the full URL is not explicitly supplied.
        if base_url is None:
            base_url = os.getenv("SEARXNG_URL") or f"http://127.0.0.1:{os.getenv('SEARXNG_PORT', '8080')}"
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.min_interval = max(0.0, float(os.getenv("SEARXNG_MIN_INTERVAL_SECONDS", "2.0")))
        # TODO bod 20: mereni latence a chyb podle enginu; omezeny backoff pri docasnem vypadku
        # vsech enginu (CAPTCHA/Suspended/timeout). Limiter ani seznam enginu se nemeni.
        self.retry_backoff_seconds = min(10.0, max(0.0, float(os.getenv("SEARXNG_RETRY_BACKOFF_SECONDS", "3.0"))))
        self.max_transient_retries = 1
        self.metrics: dict[str, Any] = {
            "requests": 0,
            "transient_retries": 0,
            "total_latency_ms": 0,
            "last_latency_ms": None,
            "max_latency_ms": None,
        }
        self.engine_errors: dict[str, dict[str, Any]] = {}

    def _acquire_global_slot(self) -> IO[str] | None:
        """Serialize and pace requests across API/worker processes on the host."""
        if self.min_interval <= 0:
            return None
        try:
            import fcntl
        except ImportError:  # pragma: no cover - non-Unix fallback
            time.sleep(self.min_interval)
            return None

        lock_path = os.getenv(
            "SEARXNG_THROTTLE_FILE",
            os.path.join(tempfile.gettempdir(), "football-analysis-engine-searxng.lock"),
        )
        lock_file = open(lock_path, "a+", encoding="ascii")
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        lock_file.seek(0)
        try:
            last_request = float(lock_file.read().strip() or "0")
        except ValueError:
            last_request = 0.0
        wait = self.min_interval - (time.time() - last_request)
        if wait > 0:
            time.sleep(wait)
        lock_file.seek(0)
        lock_file.truncate()
        lock_file.write(str(time.time()))
        lock_file.flush()
        return lock_file

    @staticmethod
    def _release_global_slot(lock_file: IO[str] | None) -> None:
        if lock_file is None:
            return
        import fcntl
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            lock_file.close()

    def _record_unresponsive_engines(self, payload: dict) -> None:
        entries = payload.get("unresponsive_engines") or []
        if not isinstance(entries, list):
            return
        seen_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for entry in entries:
            text = str(entry)
            name = text.split(" (", 1)[0].strip() or text
            info = self.engine_errors.setdefault(name, {"errors": 0, "last_error": None, "last_seen_at": None})
            info["errors"] += 1
            info["last_error"] = text
            info["last_seen_at"] = seen_at

    @staticmethod
    def _is_transient_search_error(exc: Exception) -> bool:
        if isinstance(exc, SearXNGResponseError):
            return True
        if isinstance(exc, httpx.TransportError):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code if exc.response is not None else 0
            return status >= 500 or status == 429
        return False

    def availability_report(self) -> dict[str, Any]:
        """Souhrn mereni: latence, pocty dotazu a chyby enginu (pro dolozeni pred zmenou limiteru)."""
        return {
            "base_url": self.base_url,
            "min_interval_seconds": self.min_interval,
            "metrics": dict(self.metrics),
            "engine_errors": {name: dict(info) for name, info in self.engine_errors.items()},
        }

    async def engines_availability(self) -> dict[str, Any]:
        """Overi nakonfigurovane enginy pres SearXNG /config (read-only, bez vyhledavani)."""
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(f"{self.base_url}/config")
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            return {"available": False, "error": f"{type(exc).__name__}: {exc}", "enabled_engines": []}
        engines = [e for e in (data.get("engines") or []) if isinstance(e, dict)]
        enabled = sorted(str(e["name"]) for e in engines if e.get("enabled"))
        return {
            "available": True,
            "n_engines": len(engines),
            "enabled_engines": enabled,
        }

    async def _search_once(self, params: dict[str, Any]) -> dict:
        # SearXNG botdetection loguje chybu, když chybí X-Forwarded-For/X-Real-IP (přímé volání bez proxy).
        headers = {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"}
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True, headers=headers) as client:
            response = await client.get(f"{self.base_url}/search", params=params)
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                content_type = ""
                try:
                    content_type = str(response.headers.get("content-type", ""))
                except AttributeError:
                    pass
                body_sample = str(getattr(response, "text", "") or "")[:4096].lower()
                antibot = any(marker in body_sample for marker in ANTIBOT_BODY_MARKERS)
                hint = " (anti-bot/CAPTCHA page)" if antibot else ""
                raise SearXNGResponseError(
                    f"SearXNG returned invalid JSON (HTTP {response.status_code}, "
                    f"content-type={content_type or 'unknown'}){hint}"
                ) from exc
            if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
                raise RuntimeError("SearXNG returned an unexpected JSON response")
            # Běh M976_510b: crawlery navštívily nesportovní (dospělé) domény – vyřadit hned u zdroje.
            payload["results"] = filter_blocked_results(payload["results"])
            return payload

    async def search(self, query: str, language: str = "all", page: int = 1, time_range: str | None = None) -> dict:
        params: dict[str, Any] = {
            "q": query,
            "format": "json",
            "language": language,
            "pageno": page,
        }
        if time_range:
            params["time_range"] = time_range

        # Pacing: zámek drží jen rozestup startů požadavků (max. 1 za `min_interval` napříč procesy),
        # takže souběžné dotazy research úkolu se nezřetězí na dobu celého HTTP požadavku.
        # `SEARXNG_HOLD_LOCK=1` vrací původní chování (zámek po celý požadavek).
        lock_file = await asyncio.to_thread(self._acquire_global_slot)
        if os.getenv("SEARXNG_HOLD_LOCK", "0").strip().lower() not in {"1", "true", "yes"}:
            await asyncio.to_thread(self._release_global_slot, lock_file)
            lock_file = None
        started = time.perf_counter()
        try:
            try:
                payload = await self._search_once(params)
            except Exception as exc:
                # Přechodné chyby (výpadok sítě, 5xx/429, CAPTCHA stránka místo JSON)
                # dostanou stejný omezený backoff a retry jako prázdná odpověď s unresponsive enginy.
                if self.max_transient_retries <= 0 or not self._is_transient_search_error(exc):
                    raise
                self.metrics["transient_retries"] += 1
                if self.retry_backoff_seconds > 0:
                    await asyncio.sleep(self.retry_backoff_seconds)
                payload = await self._search_once(params)
            self._record_unresponsive_engines(payload)
            # Docasny vypadek vsech enginu (0 vysledku + unresponsive): jeden omezeny backoff a opakovany dotaz.
            if not payload["results"] and payload.get("unresponsive_engines") and self.max_transient_retries > 0:
                self.metrics["transient_retries"] += 1
                if self.retry_backoff_seconds > 0:
                    await asyncio.sleep(self.retry_backoff_seconds)
                retry_payload = await self._search_once(params)
                self._record_unresponsive_engines(retry_payload)
                if retry_payload["results"] or not retry_payload.get("unresponsive_engines"):
                    payload = retry_payload
            return payload
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            self.metrics["requests"] += 1
            self.metrics["total_latency_ms"] += latency_ms
            self.metrics["last_latency_ms"] = latency_ms
            max_latency = self.metrics["max_latency_ms"]
            self.metrics["max_latency_ms"] = latency_ms if max_latency is None else max(max_latency, latency_ms)
            await asyncio.to_thread(self._release_global_slot, lock_file)
