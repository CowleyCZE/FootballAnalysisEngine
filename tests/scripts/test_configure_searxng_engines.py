# -*- coding: utf-8 -*-
"""P\u0159ep\u00edna\u010d engin\u016f SearXNG v scripts/configure_searxng.py (b\u011bh 8./9. 12. 2026).

Bing vrac\u00ed 0 v\u00fdsledk\u016f i pro jednoduch\u00e9 dotazy (docs/cli_report_2026-12-09.md),
je t\u0159eba vyzkou\u0161et jin\u00e9 enginy. Env FAE_SEARXNG_ENGINES (carkami) p\u0159ep\u00ed\u0161e
v\u00fdchoz\u00ed v\u00fdb\u011br a zad\u00e1n\u00ed enginy povol\u00ed.
"""
import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    spec = importlib.util.spec_from_file_location("configure_searxng_test", str(ROOT / "scripts" / "configure_searxng.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _prepare(tmp_path, mod):
    mod.ROOT = tmp_path
    mod.TARGET = tmp_path / "settings.yml"
    mod.TEMPLATE = ROOT / "services" / "searxng" / "core-config" / "settings.yml"
    mod.TARGET.write_text("use_default_settings: true\n", encoding="utf-8")


def test_default_engines_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("FAE_SEARXNG_ENGINES", raising=False)
    mod = _load_module()
    _prepare(tmp_path, mod)
    mod.main()
    data = yaml.safe_load(mod.TARGET.read_text(encoding="utf-8"))
    engines = {e["name"]: e["disabled"] for e in data["engines"]}
    assert set(engines) == {"yahoo", "duckduckgo", "bing", "wikipedia"}
    assert engines["bing"] is False and engines["wikipedia"] is False
    # Volba A1 (9. 12. 2026): ddg je po oživení výchozím aktivním enginem, jen yahoo zůstává zakázané.
    assert engines["duckduckgo"] is False and engines["yahoo"] is True


def test_env_override_enables_selected_engines(tmp_path, monkeypatch):
    monkeypatch.setenv("FAE_SEARXNG_ENGINES", "google,bing,wikipedia")
    mod = _load_module()
    _prepare(tmp_path, mod)
    mod.main()
    data = yaml.safe_load(mod.TARGET.read_text(encoding="utf-8"))
    engines = {e["name"]: e["disabled"] for e in data["engines"]}
    assert set(engines) == {"google", "bing", "wikipedia"}
    assert all(disabled is False for disabled in engines.values())
    # keep_only musí sledovat přepínač, jinak SearXNG enginy mimo výchozí
    # seznam úplně zahodí (běh 9. 12. 2026: google zmizel, duckduckgo se vrátil).
    assert data["use_default_settings"]["engines"]["keep_only"] == ["google", "bing", "wikipedia"]


def test_env_override_strips_whitespace_and_ignores_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("FAE_SEARXNG_ENGINES", " google , bing ")
    mod = _load_module()
    _prepare(tmp_path, mod)
    mod.main()
    data = yaml.safe_load(mod.TARGET.read_text(encoding="utf-8"))
    assert [e["name"] for e in data["engines"]] == ["google", "bing"]
