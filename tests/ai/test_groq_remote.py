# -*- coding: utf-8 -*-
"""Groq gpt-oss-120b (21. 12. 2026): strict JSON schéma, limity free plánu,
retry-after, denní čítač a strop tokenů. Vše jen přes httpx.MockTransport."""
import json

import httpx
import pytest

from app.ai.remote_client import (
    DEFAULT_MODEL,
    PROVIDER_DEFAULTS,
    RemoteLLMClient,
    _strict_schema,
)
from app.ai.schemas import AIOutput

SECRET = "gsk_test_secret_456"


def _ok(request):
    return httpx.Response(200, json={"choices": [{"message": {"content": "{\"a\": 1}"}}]})


def _client(handler, **kw):
    kw.setdefault("max_retries", 1)
    return RemoteLLMClient(api_key=SECRET, transport=httpx.MockTransport(handler), **kw)


def test_groq_default_model_is_gpt_oss_120b():
    assert DEFAULT_MODEL == "openai/gpt-oss-120b"
    assert PROVIDER_DEFAULTS["groq"]["model"] == "openai/gpt-oss-120b"
    assert PROVIDER_DEFAULTS["nvidia"]["model"] == "deepseek-ai/deepseek-v3.1"


def test_strict_schema_shape():
    schema = _strict_schema(AIOutput.model_json_schema())
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"conclusion", "key_factors", "uncertainties"}
    item = schema["properties"]["key_factors"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == {"factor", "importance", "evidence_ids"}
    assert "$defs" not in json.dumps(schema)
    assert "default" not in json.dumps(schema)


def test_groq_gpt_oss_sends_strict_json_schema_and_token_cap():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return _ok(request)

    client = _client(handler, provider="groq")
    client.json_schema = AIOutput.model_json_schema()
    assert client.generate("ahoj") == "{\"a\": 1}"
    fmt = seen["body"]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False
    assert seen["body"]["model"] == "openai/gpt-oss-120b"
    assert seen["body"]["max_completion_tokens"] == 1024
    assert seen["body"]["reasoning_effort"] == "low"


def test_nvidia_keeps_json_object_and_no_token_cap():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return _ok(request)

    client = _client(
        handler,
        provider="nvidia",
        base_url="https://integrate.api.nvidia.com/v1",
        model="deepseek-ai/deepseek-v3.1",
    )
    client.json_schema = AIOutput.model_json_schema()
    client.generate("ahoj")
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert "max_completion_tokens" not in seen["body"]


def test_groq_non_gpt_oss_model_falls_back_to_json_object():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return _ok(request)

    client = _client(handler, provider="groq", model="some/other-model")
    client.json_schema = AIOutput.model_json_schema()
    client.generate("ahoj")
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_429_respects_retry_after_header(monkeypatch):
    sleeps = []
    responses = [
        httpx.Response(429, headers={"retry-after": "7"}),
        httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
    ]
    monkeypatch.setattr("app.ai.remote_client.time.sleep", sleeps.append)
    assert _client(lambda request: responses.pop(0), max_retries=2).generate("x") == "ok"
    assert sleeps == [7.0]


def test_429_daily_limit_is_not_retried_and_key_not_leaked(monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(
            429,
            headers={"retry-after": "3600"},
            json={"error": {"message": f"Rate limit reached: requests per day (RPD) for key {SECRET}"}},
        )

    monkeypatch.setattr("app.ai.remote_client.time.sleep", lambda *_: None)
    with pytest.raises(RuntimeError) as exc:
        _client(handler, max_retries=3).generate("x")
    assert len(calls) == 1
    assert "denní limit" in str(exc.value)
    assert SECRET not in str(exc.value)


def test_oversized_prompt_is_skipped_without_call():
    calls = []

    def handler(request):
        calls.append(1)
        return _ok(request)

    with pytest.raises(RuntimeError) as exc:
        _client(handler, provider="groq").generate("x" * 30000)
    assert calls == []
    assert "příliš velký" in str(exc.value)


def test_daily_counter_blocks_after_limit(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return _ok(request)

    client = _client(
        handler,
        provider="groq",
        usage_db_path=str(tmp_path / "usage.db"),
        daily_limit=2,
    )
    client.generate("x")
    client.generate("x")
    with pytest.raises(RuntimeError) as exc:
        client.generate("x")
    assert len(calls) == 2
    assert "denní limit" in str(exc.value)
