"""Runtime settings — env-driven (.env). One place for every secret / threshold.

Load order (pydantic-settings): process env > .env file > defaults here.
Anything that changes per deployment lives here or in .env, never hard-coded
in the engines (req #3).
"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="MINIRED_", extra="ignore"
    )

    # --- LLM leader / workers (see orchestration/topology.yaml) ---------------
    anthropic_api_key: str = ""
    leader_model: str = "claude-opus-5-5"
    worker_codex_model: str = "gpt-5-codex"
    worker_grok_model: str = "grok-code-fast-1"
    worker_gemini_model: str = "gemini-2.5-pro"

    # --- Provider-agnostic LLM client (src/minired/llm) ----------------------
    # MINIRED_LLM_*. Blank model/base_url => the provider's built-in default.
    llm_provider: str = "anthropic"   # anthropic | openai | ollama | lmstudio | custom
    llm_model: str = ""               # blank => provider default
    llm_base_url: str = ""            # blank => provider default (custom must set)
    llm_api_key: str = ""             # blank => anthropic_api_key / OPENAI_API_KEY / local dummy
    llm_temperature: float = 0.2

    # --- Target sandbox -------------------------------------------------------
    sandbox_base_url: str = "http://127.0.0.1:8000"

    # --- Safety proxy / kill-switch ------------------------------------------
    scope_whitelist: str = "127.0.0.1,localhost"   # comma-separated hosts
    max_rps: float = 20.0                          # token-bucket rate limit (<=0 disables)
    kill_latency_pct: float = 30.0                 # trip if rolling p95 latency > baseline +30%
    kill_5xx_pct: float = 5.0                      # trip if rolling 5xx rate >= 5%
    max_concurrent_requests: int = 20
    redteam_id_header: str = "X-RedTeam-Session-ID"

    # --- Paths ----------------------------------------------------------------
    config_dir: str = "config"
    artifacts_dir: str = "artifacts"

    @property
    def scope_hosts(self) -> list[str]:
        return [h.strip() for h in self.scope_whitelist.split(",") if h.strip()]


@lru_cache
def get_settings() -> Settings:
    """Process-wide singleton. Import this, do not instantiate Settings yourself."""
    return Settings()
