import os
import threading
import time
from urllib.parse import urlparse


class DomainRateLimiter:
    """Minimální odstup mezi požadavky na stejnou doménu; bezpečné i při paralelním crawlu.

    TODO bod 20: doména, která vrátila 403, se na dobu cooldownu přeskočí úplně
    (žádný další požadavek na ni nevede — 403 se respektuje, ne obchází), a
    počty požadavků/403 na doménu se měří pro doložení před změnou limiteru.
    """

    def __init__(self, interval_seconds: float = 2.0,
                 forbidden_cooldown_seconds: float | None = None):
        self.interval_seconds = interval_seconds
        self.last_request_time: dict[str, float] = {}
        self._lock = threading.Lock()
        self.forbidden_cooldown_seconds = (
            float(os.getenv("FAE_FORBIDDEN_COOLDOWN_SECONDS", "900"))
            if forbidden_cooldown_seconds is None else float(forbidden_cooldown_seconds)
        )
        self.forbidden_until: dict[str, float] = {}
        self.domain_metrics: dict[str, dict[str, int]] = {}

    def wait_for_domain(self, url: str):
        domain = urlparse(url).netloc
        # Termín dalšího povoleného požadavku se rezervuje pod zámkem, spí se mimo něj:
        # vlákna na stejnou doménu se tak řadí za sebe a ostatní domény neblokují.
        with self._lock:
            now = time.time()
            slot = max(now, self.last_request_time.get(domain, 0.0) + self.interval_seconds)
            self.last_request_time[domain] = slot
            metrics = self.domain_metrics.setdefault(domain, {"requests": 0, "forbidden": 0})
            metrics["requests"] += 1
        delay = slot - now
        if delay > 0:
            time.sleep(delay)

    def mark_forbidden(self, url: str) -> None:
        domain = urlparse(url).netloc
        with self._lock:
            metrics = self.domain_metrics.setdefault(domain, {"requests": 0, "forbidden": 0})
            metrics["forbidden"] += 1
            self.forbidden_until[domain] = time.time() + self.forbidden_cooldown_seconds

    def is_forbidden(self, url: str) -> bool:
        domain = urlparse(url).netloc
        with self._lock:
            return time.time() < self.forbidden_until.get(domain, 0.0)

    def report(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {domain: dict(m) for domain, m in self.domain_metrics.items()}
