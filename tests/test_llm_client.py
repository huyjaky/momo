"""LLM layer: provider wiring + complete() + failure modes — all offline.

No live network and no running Ollama/LM Studio: provider resolution is asserted
on the built client's attributes, and complete() runs against a fake SDK injected
on ``client._sdk`` (so the openai SDK need not even be installed).
"""
from __future__ import annotations

import types

import pytest

import minired.llm.registry as registry
from minired.llm import LLMUnavailable, get_llm
from minired.llm.anthropic_client import AnthropicClient
from minired.llm.openai_client import OpenAICompatClient


def _settings(**kw):
    base = dict(
        llm_provider="anthropic",
        llm_model="",
        llm_base_url="",
        llm_api_key="",
        llm_temperature=0.2,
        anthropic_api_key="",
    )
    base.update(kw)
    return types.SimpleNamespace(**base)


@pytest.fixture
def patch_settings(monkeypatch):
    """Replace the settings singleton get_llm reads, so no .env/env leaks in."""
    def apply(**kw):
        monkeypatch.setattr(registry, "get_settings", lambda: _settings(**kw))
    return apply


# --- provider wiring -------------------------------------------------------

def test_get_llm_ollama_builds_openai_client_at_localhost(patch_settings):
    patch_settings(llm_provider="ollama")
    c = get_llm("ollama")
    assert isinstance(c, OpenAICompatClient)
    assert c.base_url == "http://localhost:11434/v1"
    assert c.api_key == "ollama"
    assert c.model == "llama3.1"


def test_get_llm_lmstudio_wiring(patch_settings):
    patch_settings()
    c = get_llm("lmstudio")
    assert isinstance(c, OpenAICompatClient)
    assert c.base_url == "http://localhost:1234/v1"
    assert c.api_key == "lm-studio"


def test_get_llm_anthropic_builds_anthropic_client(patch_settings):
    patch_settings(anthropic_api_key="sk-test")
    c = get_llm("anthropic")
    assert isinstance(c, AnthropicClient)
    assert c.model == "claude-opus-5-5"
    assert c.api_key == "sk-test"


def test_overrides_win_over_settings_and_defaults(patch_settings):
    patch_settings()
    c = get_llm("custom", base_url="http://127.0.0.1:9/v1", api_key="k", model="abliterated-7b")
    assert (c.base_url, c.api_key, c.model) == ("http://127.0.0.1:9/v1", "k", "abliterated-7b")


# --- complete() returns assistant text (fake SDK, no network) --------------

def _fake_openai_sdk(sink: dict):
    def create(**kw):
        sink.update(kw)
        msg = types.SimpleNamespace(content="canned-reply")
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])
    return types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))
    )


def test_complete_returns_assistant_text(patch_settings):
    patch_settings(llm_provider="ollama")
    c = get_llm("ollama")
    sink: dict = {}
    c._sdk = _fake_openai_sdk(sink)  # inject fake; no openai install, no call out
    out = c.complete("sys-prompt", [{"role": "user", "content": "hi"}], max_tokens=42)
    assert out == "canned-reply"
    assert sink["model"] == "llama3.1"
    assert sink["max_tokens"] == 42
    assert sink["messages"][0] == {"role": "system", "content": "sys-prompt"}


def test_anthropic_complete_concatenates_text_blocks(patch_settings):
    patch_settings(anthropic_api_key="sk-test")
    c = get_llm("anthropic")
    block = types.SimpleNamespace(type="text", text="hello-from-claude")
    resp = types.SimpleNamespace(content=[block])
    c._sdk = types.SimpleNamespace(
        messages=types.SimpleNamespace(create=lambda **kw: resp)
    )
    assert c.complete("sys", [{"role": "user", "content": "hi"}]) == "hello-from-claude"


# --- failure modes raise LLMUnavailable, never a raw SDK error -------------

def test_missing_key_raises_llmunavailable(patch_settings, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    patch_settings(llm_provider="openai")  # no key anywhere
    with pytest.raises(LLMUnavailable) as ei:
        get_llm("openai")
    assert "MINIRED_LLM_API_KEY" in str(ei.value)


def test_unknown_provider_raises_llmunavailable(patch_settings):
    patch_settings()
    with pytest.raises(LLMUnavailable):
        get_llm("does-not-exist")


def test_sdk_error_is_wrapped_not_leaked(patch_settings):
    patch_settings(llm_provider="ollama")
    c = get_llm("ollama")

    def boom(**kw):
        raise ConnectionError("connection refused")

    c._sdk = types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=boom))
    )
    with pytest.raises(LLMUnavailable):
        c.complete("s", [{"role": "user", "content": "x"}])
