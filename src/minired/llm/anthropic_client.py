"""Anthropic-native chat client (the leader model runs here).

The ``anthropic`` SDK is imported lazily so importing this module never requires
it; tests inject a fake SDK on ``self._sdk``.
"""
from __future__ import annotations

from typing import Any

from .base import LLMClient, LLMUnavailable


class AnthropicClient(LLMClient):
    def __init__(self, *, api_key: str, model: str, temperature: float = 0.2):
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self._sdk: Any = None  # built on first use; tests inject a fake here

    def _client(self) -> Any:
        if self._sdk is None:
            try:
                import anthropic
            except ImportError as e:
                raise LLMUnavailable(
                    "anthropic SDK not installed — `pip install anthropic`"
                ) from e
            self._sdk = anthropic.Anthropic(api_key=self.api_key)
        return self._sdk

    def complete(
        self,
        system: str,
        messages: list[dict],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        tools: list | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model or self.model,
            "system": system,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
        client = self._client()
        try:
            resp = client.messages.create(**payload)
        except Exception as e:  # network / auth / rate-limit — never crash the caller
            raise LLMUnavailable(f"anthropic request failed: {e}") from e
        # Anthropic returns a list of content blocks; concatenate the text ones.
        return "".join(
            getattr(b, "text", "")
            for b in resp.content
            if getattr(b, "type", None) == "text"
        )
