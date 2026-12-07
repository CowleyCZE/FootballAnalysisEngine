# -*- coding: utf-8 -*-
"""Klasifikace chyb SearXNG: CAPTCHA/anti-bot str\u00e1nka m\u00edsto JSON a p\u0159echodn\u00fd retry.

B\u011bh 18. kola Chance Ligy (7. 12. 2026): SearXNG vracel m\u00edsto JSON CAPTCHA/HTML str\u00e1nku
\u201d FAILED s obecn\u00fdm `RuntimeError: SearXNG returned invalid JSON`. Tento test garantuje,
\u017ee chyba nese HTTP status, content-type a detekci anti-bot str\u00e1nky a \u017ee se p\u0159echodn\u00e9
odpov\u011bdi opakuj\u00ed stejn\u00fdm omezen\u00fdm backoffem jako pr\u00e1zdn\u00e9 odpov\u011bdi s unresponsive enginy.
"""
import asyncio

import httpx
import pytest

from app.search.searxng_client import SearXNGClient, SearXNGResponseError


class _FakeResponse:
    def __init__(self, payload=None, status_code=200, headers=None, text=None, json_error=False):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text or ""
        self._json_error = json_error

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("GET", "http://x/search"),
                response=httpx.Response(self.status_code),
            )

    def json(self):
        if self._json_error:
            raise ValueError("Expecting value")
        return self._payload


class _FakeAsyncClient:
    responses = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None):
        return type(self).responses.pop(0)


def _install(monkeypatch, responses):
    _FakeAsyncClient.responses = list(responses)
    monkeypatch.setattr("app.search.searxng_client.httpx.AsyncClient", _FakeAsyncClient)


def _no_lock(monkeypatch):
    monkeypatch.setattr(SearXNGClient, "_acquire_global_slot", lambda self: None)
    monkeypatch.setattr(SearXNGClient, "_release_global_slot", lambda self, lock: None)


def _fast_sleep(monkeypatch):
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr("app.search.searxng_client.asyncio.sleep", fake_sleep)
    return delays


_CAPTCHA_HTML = "<html><body>Just a moment... cf-chl challenge</body></html>"


def test_captcha_page_raises_classified_error(monkeypatch):
    _no_lock(monkeypatch)
    _install(monkeypatch, [
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text=_CAPTCHA_HTML, json_error=True),
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text=_CAPTCHA_HTML, json_error=True),
    ])
    client = SearXNGClient(base_url="http://x", timeout=5)
    with pytest.raises(SearXNGResponseError) as exc_info:
        asyncio.run(client.search("q"))
    message = str(exc_info.value)
    assert "HTTP 200" in message
    assert "text/html" in message
    assert "anti-bot/CAPTCHA" in message
    assert isinstance(exc_info.value, RuntimeError)


def test_non_json_without_antibot_markers_has_no_hint(monkeypatch):
    _no_lock(monkeypatch)
    _install(monkeypatch, [
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text="<html>nic</html>", json_error=True),
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text="<html>nic</html>", json_error=True),
    ])
    client = SearXNGClient(base_url="http://x", timeout=5)
    with pytest.raises(SearXNGResponseError) as exc_info:
        asyncio.run(client.search("q"))
    assert "anti-bot/CAPTCHA" not in str(exc_info.value)


def test_invalid_json_response_is_retried_once(monkeypatch):
    _no_lock(monkeypatch)
    _fast_sleep(monkeypatch)
    _install(monkeypatch, [
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text=_CAPTCHA_HTML, json_error=True),
        _FakeResponse(payload={"results": [{"url": "https://example.com/a"}]}),
    ])
    client = SearXNGClient(base_url="http://x", timeout=5)
    payload = asyncio.run(client.search("q"))
    assert len(payload["results"]) == 1
    assert client.metrics["transient_retries"] == 1


def test_invalid_json_after_retry_raises(monkeypatch):
    _no_lock(monkeypatch)
    _fast_sleep(monkeypatch)
    _install(monkeypatch, [
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text=_CAPTCHA_HTML, json_error=True),
        _FakeResponse(status_code=200, headers={"content-type": "text/html"}, text=_CAPTCHA_HTML, json_error=True),
    ])
    client = SearXNGClient(base_url="http://x", timeout=5)
    with pytest.raises(SearXNGResponseError):
        asyncio.run(client.search("q"))
    assert client.metrics["transient_retries"] == 1


def test_http_5xx_is_transient_and_retried(monkeypatch):
    _no_lock(monkeypatch)
    _fast_sleep(monkeypatch)
    _install(monkeypatch, [
        _FakeResponse(status_code=503),
        _FakeResponse(payload={"results": [{"url": "https://example.com/a"}]}),
    ])
    client = SearXNGClient(base_url="http://x", timeout=5)
    payload = asyncio.run(client.search("q"))
    assert len(payload["results"]) == 1
    assert client.metrics["transient_retries"] == 1


def test_http_4xx_is_not_retried(monkeypatch):
    _no_lock(monkeypatch)
    _fast_sleep(monkeypatch)
    _install(monkeypatch, [_FakeResponse(status_code=403)])
    client = SearXNGClient(base_url="http://x", timeout=5)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(client.search("q"))
    assert client.metrics["transient_retries"] == 0
