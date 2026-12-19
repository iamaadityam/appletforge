from appletforge.config import LLMProviderName, Settings
from appletforge.llm.anthropic_provider import AnthropicProvider
from appletforge.llm.factory import build_provider
from appletforge.llm.ollama_provider import OllamaProvider
from appletforge.llm.openai_compat_provider import OpenAICompatProvider


def test_defaults_use_hosted_claude(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    s = Settings(_env_file=None)
    assert s.llm_provider == LLMProviderName.ANTHROPIC
    assert s.claude_model == "claude-opus-5-5"


def test_env_vars_override(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1")
    monkeypatch.setenv("METRICS_PORT", "9999")
    s = Settings(_env_file=None)
    assert s.llm_provider == LLMProviderName.OLLAMA
    assert s.ollama_model == "llama3.1"
    assert s.metrics_port == 9999


def test_foreign_anthropic_model_env_is_ignored(monkeypatch):
    # Claude Code and other tools export ANTHROPIC_MODEL for themselves.
    monkeypatch.setenv("ANTHROPIC_MODEL", "some/other-model")
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)
    assert Settings(_env_file=None).claude_model == "claude-opus-5-5"
    monkeypatch.setenv("CLAUDE_MODEL", "claude-sonnet-5-5")
    assert Settings(_env_file=None).claude_model == "claude-sonnet-5-5"


def test_empty_secret_is_unset(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    s = Settings(_env_file=None)
    assert s.secret("anthropic_api_key") is None
    assert s.redacted()["anthropic_api_key"] == "not set"


def test_redacted_hides_secrets():
    s = Settings(_env_file=None, anthropic_api_key="sk-ant-secret", github_token="ghp_x")
    red = s.redacted()
    assert "sk-ant-secret" not in str(red)
    assert red["anthropic_api_key"] == "•••• set"
    assert red["tinyfish_api_key"] == "not set"
    assert s.secret("anthropic_api_key") == "sk-ant-secret"


def test_factory_selects_provider():
    assert isinstance(
        build_provider(Settings(_env_file=None, anthropic_api_key="k")), AnthropicProvider
    )
    assert isinstance(
        build_provider(Settings(_env_file=None, llm_provider="ollama")), OllamaProvider
    )
    assert isinstance(
        build_provider(Settings(_env_file=None, llm_provider="openai_compat")),
        OpenAICompatProvider,
    )
