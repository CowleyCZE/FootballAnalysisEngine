# -*- coding: utf-8 -*-
"""TODO bod 20 - mereni dostupnosti SearXNG (latence, chyby enginu, backoff, /config).

Limitery a seznam enginu se nemeni; pri docasnem vypadku vsech enginu prijde
jeden omezeny backoff a dotaz se opakuje.
"""
import asyncio

from app.search.searxng_client import SearXNGClient


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def _payload(results=1, unresponsive=None):
    data = {"results": [{"url": "https://example.com/a"} for _ in range(results)]}
    if unresponsive:
        data["unresponsive_engines"] = unresponsive
    return data


def _install_client(monkeypatch, responses, calls):
    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, params=None):
            calls.append(url)
            if url.endswith("/config"):
                return responses["config"]
            return responses["search"]

    monkeypatch.setattr("app.search.searxng_client.httpx.AsyncClient", _FakeAsyncClient)


def _fast_sleep(monkeypatch):
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr("app.search.searxng_client.asyncio.sleep", fake_sleep)
    return delays


def _no_lock(monkeypatch):
    monkeypatch.setattr(SearXNGClient, "_acquire_global_slot", lambda self: None)
    monkeypatch.setattr(SearXNGClient, "_release_global_slot", lambda self, lock: None)


def test_metrics_record_latency_and_requests(monkeypatch):
    _no_lock(monkeypatch)
    calls = []
    _install_client(monkeypatch, {"search": _FakeResponse(_payload(results=2)), "config": None}, calls)
    client = SearXNGClient(base_url="http://x", timeout=5)
    payload = asyncio.run(client.search("q"))
    assert len(payload["results"]) == 2
    assert client.metrics["requests"] == 1
    assert client.metrics["last_latency_ms"] is not None
    assert client.metrics["max_latency_ms"] >= client.metrics["last_latency_ms"]
    assert client.metrics["total_latency_ms"] >= client.metrics["last_latency_ms"]


def test_transient_outage_triggers_one_backoff_retry(monkeypatch):
    _no_lock(monkeypatch)
    delays = _fast_sleep(monkeypatch)
    calls = []
    search_response = _FakeResponse(_payload(
        results=0,
        unresponsive=["duckduckgo (CAPTCHA required)", "yahoo (Suspended: HTTP error)"],
    ))
    _install_client(monkeypatch, {"search": search_response, "config": None}, calls)
    client = SearXNGClient(base_url="http://x", timeout=5)
    payload = asyncio.run(client.search("q"))
    assert client.metrics["transient_retries"] == 1
    assert delays == [client.retry_backoff_seconds]
    assert client.engine_errors["duckduckgo"]["errors"] == 2
    assert "CAPTCHA" in client.engine_errors["duckduckgo"]["last_error"]
    assert "Suspended" in client.engine_errors["yahoo"]["last_error"]
    assert client.engine_errors["yahoo"]["last_seen_at"]


def test_no_retry_when_results_present(monkeypatch):
    _no_lock(monkeypatch)
    delays = _fast_sleep(monkeypatch)
    calls = []
    _install_client(monkeypatch, {"search": _FakeResponse(_payload(results=3)), "config": None}, calls)
    client = SearXNGClient(base_url="http://x", timeout=5)
    asyncio.run(client.search("q"))
    assert client.metrics["transient_retries"] == 0
    assert delays == []


def test_retry_still_empty_returns_payload_with_engine_errors(monkeypatch):
    _no_lock(monkeypatch)
    _fast_sleep(monkeypatch)
    calls = []
    empty = _FakeResponse(_payload(results=0, unresponsive=["duckduckgo (timeout)"]))
    _install_client(monkeypatch, {"search": empty, "config": None}, calls)
    client = SearXNGClient(base_url="http://x", timeout=5)
    payload = asyncio.run(client.search("q"))
    assert payload["results"] == []
    assert client.metrics["transient_retries"] == 1
    assert client.engine_errors["duckduckgo"]["errors"] == 2


def test_availability_report_contains_metrics_and_engine_errors(monkeypatch):
    _no_lock(monkeypatch)
    calls = []
    _install_client(monkeypatch, {
        "search": _FakeResponse(_payload(results=0, unresponsive=["yahoo (Suspended: access denied)"])),
        "config": None,
    }, calls)
    client = SearXNGClient(base_url="http://x", timeout=5)
    asyncio.run(client.search("q"))
    report = client.availability_report()
    assert report["base_url"] == "http://x"
    assert report["metrics"]["requests"] == 1
    assert "yahoo" in report["engine_errors"]


def test_engines_availability_reads_config_endpoint(monkeypatch):
    _no_lock(monkeypatch)
    calls = []
    config = _FakeResponse({"engines": [
        {"name": "duckduckgo", "enabled": True},
        {"name": "yahoo", "enabled": True},
        {"name": "bing", "enabled": False},
    ]})
    _install_client(monkeypatch, {"search": None, "config": config}, calls)
    client = SearXNGClient(base_url="http://x", timeout=5)
    report = asyncio.run(client.engines_availability())
    assert report["available"] is True
    assert report["enabled_engines"] == ["duckduckgo", "yahoo"]
    assert report["n_engines"] == 3


def test_engines_availability_reports_error_without_searxng(monkeypatch):
    class _BrokenAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            raise ConnectionError("refused")

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr("app.search.searxng_client.httpx.AsyncClient", _BrokenAsyncClient)
    client = SearXNGClient(base_url="http://x", timeout=5)
    report = asyncio.run(client.engines_availability())
    assert report["available"] is False
    assert report["enabled_engines"] == []
    assert "ConnectionError" in report["error"]
