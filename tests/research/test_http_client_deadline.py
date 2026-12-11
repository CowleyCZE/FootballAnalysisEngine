# -*- coding: utf-8 -*-
"""Celkový deadlin na stáhnutí těla odpovědi (běh 142, 11. 12. 2026).

httpx read-timeout se resetuje každým doručeným chunkem — server posílající malý
chunk po ~15 s (en.24score.com) blokoval crawl vlákno 1 h 48 min a RESEARCH job
zůstal CLAIMED. `body_deadline_seconds` limituje Čas celého stahování těla.
"""
import asyncio

import httpx
import pytest

from app.crawler.config import CrawlerSettings, load_crawler_settings
from app.crawler.http_client import HTTPClient


def _slow_drip_client(deadline: float) -> HTTPClient:
    """HTTPClient s MockTransportem, který kapalinky posílá chunky dél, než vyprší deadlin."""
    settings = CrawlerSettings(
        timeout_seconds=30.0,
        connect_timeout_seconds=5.0,
        max_retries=1,
        body_deadline_seconds=deadline,
    )

    async def drip():
        for _ in range(200):
            await asyncio.sleep(0.02)
            yield b"x" * 8

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, content=drip())

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, **kwargs):
            kwargs["transport"] = transport
            super().__init__(**kwargs)

    return HTTPClient(settings=settings), PatchedClient


@pytest.mark.asyncio
async def test_slow_drip_body_is_aborted_by_deadline(monkeypatch):
    client, patched = _slow_drip_client(deadline=0.1)
    monkeypatch.setattr("app.crawler.http_client.httpx.AsyncClient", patched)
    result = await client.fetch("https://slow-drip.example.com/match")
    assert not result.success
    assert "deadline" in (result.error or "")


@pytest.mark.asyncio
async def test_fast_body_passes(monkeypatch):
    settings = CrawlerSettings(timeout_seconds=10.0, connect_timeout_seconds=5.0, max_retries=1, body_deadline_seconds=5.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>ok</html>")

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    class PatchedClient(real_client):
        def __init__(self, **kwargs):
            kwargs["transport"] = transport
            super().__init__(**kwargs)

    monkeypatch.setattr("app.crawler.http_client.httpx.AsyncClient", PatchedClient)
    result = await HTTPClient(settings=settings).fetch("https://fast.example.com/a")
    assert result.success
    assert "<html>ok</html>" in (result.html or "")


def test_body_deadline_setting_parsed_from_config(tmp_path):
    cfg = tmp_path / "crawler.yaml"
    cfg.write_text(
        "crawler:\n"
        "  timeout_seconds: 20\n"
        "  body_deadline_seconds: 90\n",
        encoding="utf-8",
    )
    assert load_crawler_settings(cfg).body_deadline_seconds == 90.0
    assert load_crawler_settings(tmp_path / "missing.yaml").body_deadline_seconds == 60.0
