"""Provider-agnostic LLM layer for the red-team agent.

    from minired.llm import get_llm
    llm = get_llm()  # provider from MINIRED_LLM_PROVIDER (default: anthropic)
    text = llm.complete("you are ...", [{"role": "user", "content": "..."}])

Providers: ``anthropic`` (native), ``openai``, ``ollama``, ``lmstudio``, and
``custom`` — any OpenAI-compatible base_url, e.g. an abliterated / uncensored
model served by Ollama or LM Studio. Switch provider via ``MINIRED_LLM_PROVIDER``
and the ``MINIRED_LLM_*`` settings, or pass ``get_llm(provider, **overrides)``.
"""
from .base import LLMClient, LLMUnavailable, Message
from .registry import get_llm

__all__ = ["get_llm", "LLMClient", "LLMUnavailable", "Message"]
