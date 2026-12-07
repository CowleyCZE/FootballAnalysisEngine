# -*- coding: utf-8 -*-
"""Preflight kontrola engin\u016f SearXNG p\u0159ed b\u011bhem research workera.

Revertovan\u00e1 konfigurace SearXNG (znovu aktivn\u00ed duckduckgo/yahoo, chyb\u011bj\u00edc\u00ed bing/wikipedia)
se projevuje a\u017e jako hromadn\u00e9 FAILED (CAPTCHA/Suspended). Preflight varuje hned na startu
a odkazuje na scripts/configure_searxng.py.
"""
import logging

from app.workers import research_worker
from app.workers.research_worker import _warn_on_searxng_engines


class _FakeClient:
    def __init__(self, report):
        self._report = report

    async def engines_availability(self):
        return self._report


class _FakeSearchEngine:
    def __init__(self, report):
        self.client = _FakeClient(report)


class _FakeAdapter:
    def __init__(self, report):
        self.search_engine = _FakeSearchEngine(report)


class _FakeEngine:
    def __init__(self, report):
        self.search_adapter = _FakeAdapter(report)


def _reset(monkeypatch):
    monkeypatch.setattr(research_worker, "_ENGINE_PREFLIGHT_STATE", {"checked": False})


def test_preflight_warns_on_reverted_configuration(monkeypatch, caplog):
    _reset(monkeypatch)
    report = {"available": True, "n_engines": 4, "enabled_engines": ["bing", "duckduckgo", "wikipedia", "yahoo"]}
    with caplog.at_level(logging.WARNING, logger="app.workers.research_worker"):
        _warn_on_searxng_engines(_FakeEngine(report))
    assert any("configure_searxng.py" in rec.message for rec in caplog.records)


def test_preflight_silent_on_expected_configuration(monkeypatch, caplog):
    _reset(monkeypatch)
    report = {"available": True, "n_engines": 2, "enabled_engines": ["bing", "wikipedia"]}
    with caplog.at_level(logging.WARNING, logger="app.workers.research_worker"):
        _warn_on_searxng_engines(_FakeEngine(report))
    assert not any("enginy neodpov\u00eddaj\u00ed" in rec.message for rec in caplog.records)


def test_preflight_runs_once_per_process(monkeypatch):
    state = {"checked": False}
    monkeypatch.setattr(research_worker, "_ENGINE_PREFLIGHT_STATE", state)

    class _ExplodingClient:
        async def engines_availability(self):
            raise AssertionError("preflight must run only once per process")

    engine = _FakeEngine.__new__(_FakeEngine)
    engine.search_adapter = type("A", (), {"search_engine": type("S", (), {"client": _ExplodingClient()})()})()
    state["checked"] = True
    _warn_on_searxng_engines(engine)


def test_preflight_handles_unavailable_searxng(monkeypatch, caplog):
    _reset(monkeypatch)
    report = {"available": False, "error": "ConnectionError: refused", "enabled_engines": []}
    with caplog.at_level(logging.WARNING, logger="app.workers.research_worker"):
        _warn_on_searxng_engines(_FakeEngine(report))
    assert any("nen\u00ed dostupn\u00fd" in rec.message for rec in caplog.records)
