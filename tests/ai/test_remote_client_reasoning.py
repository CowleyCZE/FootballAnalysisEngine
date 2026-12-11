# -*- coding: utf-8 -*-
"""Bod AI/Reasoning: cisteni vystupu reasoning modelu (think bloky, reasoning_content)
pred JSON parse v RemoteLLMClient."""
import json

import httpx

from app.ai.remote_client import RemoteLLMClient, extract_json_payload

SECRET = "nvapi_test_key_123"


def _client(handler):
    return RemoteLLMClient(api_key=SECRET, max_retries=1, transport=httpx.MockTransport(handler))


def _respond(content):
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    return handler


def test_extract_json_payload_strips_think_block():
    text = " Tooka uvaha pred odpovedi. " + '{"conclusion": "ok"}'
    text = text.replace("Tooka", "<think>") .replace("uvaha", "uvaha</think" + ">")
    assert extract_json_payload(text) == '{"conclusion": "ok"}'


def test_extract_json_payload_handles_unterminated_think():
    text = "<think" + ">dlouha uvaha bez ukonceni"
    assert extract_json_payload(text) == ""


def test_extract_json_payload_extracts_json_from_prose():
    assert extract_json_payload('Here is the JSON: {"a": 1} hope it helps') == '{"a": 1}'


def test_extract_json_payload_passthrough_non_json():
    assert extract_json_payload("ok") == "ok"
    assert extract_json_payload('{"a": 1}') == '{"a": 1}'


def test_generate_strips_think_block_before_return():
    payload = json.dumps({"a": 1})
    content = "<think" + ">uvaha</think" + ">" + payload
    out = _client(_respond(content)).generate("x")
    assert out == payload


def test_generate_prefers_content_over_reasoning_content():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {
            "content": '{"a": 1}',
            "reasoning_content": "dlouha uvaha",
        }}]})
    assert _client(handler).generate("x") == '{"a": 1}'


def test_generate_uses_reasoning_content_when_content_missing():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {
            "reasoning_content": "..." + '{"a": 1}',
        }}]})
    assert _client(handler).generate("x") == '{"a": 1}'
