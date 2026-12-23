"""OpenAI-compatible client (Groq/OpenRouter) against a mocked HTTP transport."""
import httpx
import pytest

import prag.llm as llm_mod
from prag.llm import LLMError, OpenAICompatLLM


def make(handler):
    llm = OpenAICompatLLM("groq", "https://api.groq.com/openai/v1", "gsk_test", "llama-3.3-70b-versatile")
    llm._http = httpx.Client(transport=httpx.MockTransport(handler), headers=llm._http.headers)
    return llm


def ok_body(text="hello"):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def test_success_sends_model_messages_and_key():
    seen = {}
    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["url"] = str(req.url)
        seen["body"] = req.read()
        return httpx.Response(200, json=ok_body("answer [acme-handbook]"))
    out = make(handler).generate([{"role": "user", "content": "q"}])
    assert out == "answer [acme-handbook]"
    assert seen["auth"] == "Bearer gsk_test"
    assert seen["url"].endswith("/chat/completions") and b"llama-3.3-70b-versatile" in seen["body"]


def test_rate_limit_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    calls = iter([httpx.Response(429, headers={"retry-after": "1"}, json={}), httpx.Response(200, json=ok_body())])
    assert make(lambda req: next(calls)).generate([]) == "hello"


def test_rate_limit_exhausted_gives_friendly_error(monkeypatch):
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    with pytest.raises(LLMError, match="rate limit"):
        make(lambda req: httpx.Response(429, headers={"retry-after": "3"}, json={})).generate([])


def test_bad_key_gives_friendly_error():
    with pytest.raises(LLMError, match="rejected the API key"):
        make(lambda req: httpx.Response(401, json={"error": {"message": "Invalid API Key"}})).generate([])


def test_health_checks_model_is_offered():
    good = make(lambda req: httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})).health()
    assert good["ok"] and good["hosted"] and good["provider"] == "groq"
    bad = make(lambda req: httpx.Response(200, json={"data": [{"id": "other"}]})).health()
    assert not bad["ok"] and "LLM_MODEL" in bad["detail"]


def _fallback_llm(handler, model="qwen/qwen3.8-27b", fallbacks=("qwen/qwen3.8-27b", "openai/gpt-oss-120b")):
    llm = OpenAICompatLLM("groq", "https://api.groq.com/openai/v1", "gsk_test", model, fallback_models=list(fallbacks))
    llm._http = httpx.Client(transport=httpx.MockTransport(handler), headers=llm._http.headers)
    return llm


def test_retired_default_model_falls_back_to_available_one():
    used = {}
    def handler(req: httpx.Request):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-120b"}]})
        used["body"] = req.read()
        return httpx.Response(200, json=ok_body())
    llm = _fallback_llm(handler)
    assert llm.generate([]) == "hello"
    assert llm.model == "openai/gpt-oss-120b" and b"gpt-oss-120b" in used["body"]
    assert llm.health()["ok"]


def test_pinned_model_is_never_substituted():
    llm = _fallback_llm(lambda req: httpx.Response(200, json={"data": [{"id": "other"}]}), fallbacks=())
    h = llm.health()
    assert llm.model == "qwen/qwen3.8-27b" and not h["ok"] and "LLM_MODEL" in h["detail"]


def test_reasoning_blocks_are_stripped():
    out = make(lambda req: httpx.Response(200, json=ok_body("<think>secret chain of thought</think>\nThe answer [acme-handbook]"))).generate([])
    assert out == "The answer [acme-handbook]"


def test_streaming_parses_sse_and_retries_before_the_first_token(monkeypatch):
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    sse = ('data: {"choices":[{"delta":{"role":"assistant"}}]}\n\ndata: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
           ': ping\n\ndata: {"choices":[{"delta":{"content":"lo"}}]}\n\ndata: {"choices":[]}\n\ndata: [DONE]\n\n')
    calls = iter([httpx.Response(429, headers={"retry-after": "1"}, json={}), httpx.Response(200, text=sse)])
    assert list(make(lambda req: next(calls)).stream([])) == ["Hel", "lo"]


def test_streaming_errors_are_friendly():
    with pytest.raises(LLMError, match="rejected the API key"):
        list(make(lambda req: httpx.Response(401, json={})).stream([]))
    with pytest.raises(LLMError, match="overloaded"):
        list(make(lambda req: httpx.Response(200, text='data: {"error":{"message":"overloaded"}}\n\n')).stream([]))
