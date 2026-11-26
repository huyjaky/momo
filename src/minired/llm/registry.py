"""Build the right ``LLMClient`` from settings + optional per-call overrides.

Providers that speak the OpenAI wire format (``openai``, ``ollama``, ``lmstudio``,
``custom``) share one adapter and differ only by base_url / key / model;
``anthropic`` is native. Resolution order for each field:
``override kwarg`` > ``MINIRED_LLM_*`` setting > provider default.
"""
from __future__ import annotations

import os
from typing import Any

from ..settings import get_settings
from .anthropic_client import AnthropicClient
from .base import LLMClient, LLMUnavailable
from .openai_client import OpenAICompatClient

# Per-provider defaults. "kind" picks the adapter; local providers carry a dummy
# "api_key" because their servers accept any string.
_PROVIDERS: dict[str, dict[str, str]] = {
    "anthropic": {"kind": "anthropic", "base_url": "", "model": "claude-opus-5-5"},
    "openai": {"kind": "openai", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "ollama": {"kind": "openai", "base_url": "http://localhost:11434/v1", "model": "llama3.1", "api_key": "ollama"},
    "lmstudio": {"kind": "openai", "base_url": "http://localhost:1234/v1", "model": "local-model", "api_key": "lm-studio"},
    "custom": {"kind": "openai", "base_url": "", "model": "", "api_key": "sk-local"},
}


def get_llm(provider: str | None = None, **overrides: Any) -> LLMClient:
    """Return a configured client for ``provider`` (default: ``MINIRED_LLM_PROVIDER``).

    Raises ``LLMUnavailable`` (never a raw SDK error) when the provider is unknown
    or a required key / base_url / model is missing, naming the env var to set.
    """
    s = get_settings()
    name = (provider or s.llm_provider or "anthropic").strip().lower()
    spec = _PROVIDERS.get(name)
    if spec is None:
        raise LLMUnavailable(
            f"unknown LLM provider {name!r}; set MINIRED_LLM_PROVIDER to one of {sorted(_PROVIDERS)}"
        )

    base_url = overrides.get("base_url") or s.llm_base_url or spec["base_url"]
    model = overrides.get("model") or s.llm_model or spec["model"]
    temperature = overrides.get("temperature", s.llm_temperature)

    if spec["kind"] == "anthropic":
        key = overrides.get("api_key") or s.llm_api_key or s.anthropic_api_key
        if not key:
            raise LLMUnavailable(
                "anthropic provider needs a key — set MINIRED_ANTHROPIC_API_KEY "
                "(or MINIRED_LLM_API_KEY)"
            )
        return AnthropicClient(api_key=key, model=model, temperature=temperature)

    # OpenAI-compatible: openai / ollama / lmstudio / custom.
    key = (
        overrides.get("api_key")
        or s.llm_api_key
        or spec.get("api_key")
        or os.environ.get("OPENAI_API_KEY", "")
    )
    if not key:
        raise LLMUnavailable(
            f"{name} provider needs a key — set MINIRED_LLM_API_KEY (or OPENAI_API_KEY)"
        )
    if not base_url:
        raise LLMUnavailable(
            f"{name} provider needs a base_url — set MINIRED_LLM_BASE_URL"
        )
    if not model:
        raise LLMUnavailable(
            f"{name} provider needs a model — set MINIRED_LLM_MODEL"
        )
    return OpenAICompatClient(
        base_url=base_url, api_key=key, model=model, temperature=temperature
    )
