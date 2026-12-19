"""Build the configured provider (strategy pattern selected by env var)."""

from __future__ import annotations

from appletforge.config import LLMProviderName, Settings
from appletforge.llm.base import LLMProvider


def build_provider(settings: Settings) -> LLMProvider:
    match settings.llm_provider:
        case LLMProviderName.ANTHROPIC:
            from appletforge.llm.anthropic_provider import AnthropicProvider

            return AnthropicProvider(
                model=settings.claude_model,
                max_tokens=settings.llm_max_tokens,
                api_key=settings.secret("anthropic_api_key"),
                effort=settings.claude_reasoning_effort,
                timeout=settings.llm_timeout_seconds,
                refusal_fallback=settings.claude_refusal_fallback,
            )
        case LLMProviderName.OLLAMA:
            from appletforge.llm.ollama_provider import OllamaProvider

            return OllamaProvider(
                model=settings.ollama_model,
                max_tokens=min(settings.llm_max_tokens, 16000),
                base_url=settings.ollama_base_url,
                timeout=settings.llm_timeout_seconds,
            )
        case LLMProviderName.OPENAI_COMPAT:
            from appletforge.llm.openai_compat_provider import OpenAICompatProvider

            return OpenAICompatProvider(
                model=settings.openai_compat_model,
                max_tokens=min(settings.llm_max_tokens, 16000),
                base_url=settings.openai_compat_base_url,
                api_key=settings.secret("openai_compat_api_key"),
                timeout=settings.llm_timeout_seconds,
            )
    raise ValueError(f"unsupported LLM provider: {settings.llm_provider}")
