"""Provider-agnostic LLM contract.

The red-team agent depends on THIS, never on a vendor SDK. A client that is
unconfigured or whose endpoint/SDK is unreachable raises ``LLMUnavailable``
instead of leaking a raw SDK exception up to the caller.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TypedDict


class LLMUnavailable(RuntimeError):
    """Provider SDK missing, key/base_url unconfigured, or endpoint unreachable.

    Always carries a message naming the env var to set or the fix to make. The
    caller never sees a raw SDK error — wrap it in this.
    """


class Message(TypedDict):
    role: str  # "user" | "assistant"
    content: str


class LLMClient(ABC):
    """Text completion over a chat transcript.

    ``system`` is the system prompt, ``messages`` the user/assistant turns
    (``[{"role": ..., "content": ...}]``). ``complete`` returns the assistant's
    text, or raises ``LLMUnavailable``.
    """

    model: str

    @abstractmethod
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
        ...
