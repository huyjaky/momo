"""OpenAI-compatible chat client.

One adapter serves ``openai``, ``ollama``, ``lmstudio`` and any custom /
abliterated endpoint — they differ only by ``base_url`` + ``api_key`` + ``model``
(Ollama and LM Studio expose an OpenAI-compatible ``/v1`` surface). The ``openai``
SDK is imported lazily so importing this module never requires it; tests inject a
fake SDK on ``self._sdk``.
"""
from __future__ import annotations

from typing import Any

from .base import LLMClient, LLMUnavailable


class OpenAICompatClient(LLMClient):
    def __init__(
        self, *, base_url: str, api_key: str, model: str, temperature: float = 0.2
    ):
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self._sdk: Any = None  # built on first use; tests inject a fake here

    def _client(self) -> Any:
        if self._sdk is None:
            try:
                from openai import OpenAI
            except ImportError as e:
                raise LLMUnavailable(
                    "openai SDK not installed — `pip install openai`"
                ) from e
            self._sdk = OpenAI(base_url=self.base_url, api_key=self.api_key)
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
            "messages": [{"role": "system", "content": system}, *messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
        client = self._client()
        try:
            resp = client.chat.completions.create(**payload)
        except Exception as e:  # network / auth / rate-limit — never crash the caller
            raise LLMUnavailable(
                f"openai-compatible request to {self.base_url} failed: {e}"
            ) from e
        return resp.choices[0].message.content or ""
