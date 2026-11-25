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

    # --- Target sandbox -------------------------------------------------------
    sandbox_base_url: str = "http://127.0.0.1:8000"

    # --- Safety proxy / kill-switch ------------------------------------------
    scope_whitelist: str = "127.0.0.1,localhost"   # comma-separated hosts
    max_rps: float = 20.0
    kill_latency_pct: float = 30.0                 # pause if p95 latency +30%
    kill_5xx_pct: float = 5.0                      # pause if 5xx rate > 5%
    kill_cpu_pct: float = 80.0                     # pause if target CPU > 80%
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
