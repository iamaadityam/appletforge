"""Twelve-factor configuration.

Every setting comes from environment variables (or a local ``.env`` file in
development). Nothing secret is ever hard-coded, and the same image runs in
dev, CI, Docker Compose and Kubernetes by changing only the environment.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMProviderName(StrEnum):
    """Supported model back-ends.

    ``anthropic`` (Claude) is the hosted default. ``ollama`` runs a local model;
    ``openai_compat`` talks to any ``/v1/chat/completions`` endpoint, local
    (LM Studio, vLLM, llama.cpp server) or hosted (OpenRouter, Groq, Together).
    Switching is a config change (``LLM_PROVIDER``), never a code change.
    """

    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"
    OPENAI_COMPAT = "openai_compat"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- application ---------------------------------------------------------
    app_env: str = Field(default="development", description="development | staging | production")
    log_level: str = "INFO"
    log_json: bool = Field(default=False, description="Emit JSON logs (enable in containers)")

    # --- LLM -------------------------------------------------------------------
    llm_provider: LLMProviderName = LLMProviderName.ANTHROPIC
    llm_max_tokens: int = 64000
    llm_timeout_seconds: float = 600.0

    anthropic_api_key: SecretStr | None = None
    # Named CLAUDE_* rather than ANTHROPIC_MODEL so tools that export
    # ANTHROPIC_MODEL for themselves (e.g. Claude Code) cannot hijack it.
    claude_model: str = "claude-opus-5-5"
    claude_reasoning_effort: str = Field(
        default="high", description="low | medium | high | xhigh | max"
    )
    claude_refusal_fallback: bool = Field(
        default=True,
        description="Use the server-side refusal fallback so a declined request is retried "
        "on another model instead of failing.",
    )

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:7b"

    openai_compat_base_url: str = "http://localhost:1234/v1"
    openai_compat_model: str = "local-model"
    openai_compat_api_key: SecretStr | None = None

    # --- data sources ----------------------------------------------------------
    github_token: SecretStr | None = Field(
        default=None, description="Optional; raises the GitHub API rate limit from 60 to 5000/h"
    )
    github_api_url: str = "https://api.github.com"

    tinyfish_api_key: SecretStr | None = None
    tinyfish_search_url: str = "https://api.search.tinyfish.ai/"
    tinyfish_fetch_url: str = "https://api.fetch.tinyfish.ai/"
    tinyfish_agent_url: str = "https://agent.tinyfish.ai/v1/automation/run"
    http_timeout_seconds: float = 60.0

    # --- integration engine ----------------------------------------------------
    workspace_root: Path = Field(
        default=Path("./workspaces"),
        description="Directory that holds the projects the chatbot is allowed to modify",
    )
    max_source_files: int = 12
    max_source_file_bytes: int = 60_000
    max_target_files: int = 15
    git_author_name: str = "Applet Forge Bot"
    git_author_email: str = "appletforge-bot@users.noreply.github.com"

    # --- observability ---------------------------------------------------------
    metrics_enabled: bool = True
    metrics_port: int = 9108

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    def secret(self, name: str) -> str | None:
        """Plain value of a secret; empty strings count as unset."""
        value = getattr(self, name)
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        return value or None

    def redacted(self) -> dict[str, object]:
        """Settings safe to show in the UI or logs (secrets reduced to set / unset)."""
        out: dict[str, object] = {}
        for key, value in self.model_dump().items():
            if isinstance(getattr(self, key), SecretStr) or key.endswith(("_key", "_token")):
                out[key] = "•••• set" if self.secret(key) else "not set"
            else:
                out[key] = str(value) if isinstance(value, Path) else value
        return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
