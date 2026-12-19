import json
from types import SimpleNamespace

import httpx
import pytest

from appletforge.llm.anthropic_provider import FALLBACK_BETA, AnthropicProvider
from appletforge.llm.base import LLMError, LLMRefusalError
from appletforge.llm.jsonutil import extract_json
from appletforge.llm.ollama_provider import OllamaProvider
from appletforge.llm.openai_compat_provider import OpenAICompatProvider

from .conftest import FakeLLM, mock_transport

# -- jsonutil ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1}',
        'Here you go:\n```json\n{"a": 1}\n```\nEnjoy',
        'Sure! {"a": 1} hope that helps',
    ],
)
def test_extract_json_variants(text):
    assert extract_json(text) == {"a": 1}


def test_extract_json_failure():
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_complete_json_wraps_bad_output():
    llm = FakeLLM(["definitely not json"])
    with pytest.raises(LLMError, match="malformed JSON"):
        llm.complete_json("sys", [{"role": "user", "content": "x"}], {"type": "object"})


# -- Anthropic (SDK client replaced by a stub) -------------------------------------------


class _Stream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


def _message(text="hello", stop_reason="end_turn"):
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        model="claude-opus-5-5",
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=11, output_tokens=7),
    )


def _client(message, calls):
    def stream(**kwargs):
        calls.append(kwargs)
        return _Stream(message)

    return SimpleNamespace(
        messages=SimpleNamespace(stream=stream),
        beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)),
    )


def test_anthropic_request_shape_with_fallback_and_schema():
    calls: list[dict] = []
    provider = AnthropicProvider(
        model="claude-opus-5-5", max_tokens=64000, client=_client(_message('{"x":1}'), calls)
    )
    out = provider.complete_json("sys", [{"role": "user", "content": "hi"}], {"type": "object"})
    assert out == {"x": 1}
    sent = calls[0]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["betas"] == [FALLBACK_BETA]
    assert sent["fallbacks"] == "default"
    assert sent["output_config"]["effort"] == "high"
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": {"type": "object"}}
    assert "thinking" not in sent  # adaptive thinking is the model default


def test_anthropic_without_fallback_uses_plain_stream():
    calls: list[dict] = []
    provider = AnthropicProvider(
        model="m", max_tokens=10, refusal_fallback=False, client=_client(_message(), calls)
    )
    resp = provider.complete("sys", [{"role": "user", "content": "hi"}])
    assert resp.text == "hello"
    assert resp.input_tokens == 11
    assert "betas" not in calls[0]


def test_anthropic_refusal_and_truncation():
    provider = AnthropicProvider(
        model="m", max_tokens=10, client=_client(_message(stop_reason="refusal"), [])
    )
    with pytest.raises(LLMRefusalError):
        provider.complete("s", [{"role": "user", "content": "x"}])
    provider = AnthropicProvider(
        model="m", max_tokens=10, client=_client(_message(stop_reason="max_tokens"), [])
    )
    with pytest.raises(LLMError, match="output tokens"):
        provider.complete("s", [{"role": "user", "content": "x"}])


# -- Ollama ---------------------------------------------------------------------------------


def test_ollama_chat_and_schema():
    seen = {}

    def chat(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "qwen",
                "message": {"content": '{"ok": true}'},
                "prompt_eval_count": 5,
                "eval_count": 3,
                "done_reason": "stop",
            },
        )

    provider = OllamaProvider(
        model="qwen",
        max_tokens=100,
        transport=mock_transport({"localhost/api/chat": chat}),
    )
    out = provider.complete_json("sys", [{"role": "user", "content": "q"}], {"type": "object"})
    assert out == {"ok": True}
    assert seen["messages"][0] == {"role": "system", "content": "sys"}
    assert seen["format"] == {"type": "object"}
    assert seen["stream"] is False


def test_ollama_health_reports_missing_model():
    provider = OllamaProvider(
        model="qwen",
        max_tokens=1,
        transport=mock_transport({"localhost/api/tags": {"models": [{"name": "llama3:latest"}]}}),
    )
    ok, detail = provider.health()
    assert not ok and "ollama pull qwen" in detail


# -- OpenAI-compatible local servers -----------------------------------------------------


def test_openai_compat_retries_without_schema_on_400():
    bodies = []

    def chat(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(
            200,
            json={
                "model": "local",
                "choices": [{"message": {"content": '```json\n{"a": 2}\n```'}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2},
            },
        )

    provider = OpenAICompatProvider(
        model="local",
        max_tokens=50,
        base_url="http://llm.test/v1",
        transport=mock_transport({"llm.test/v1/chat/completions": chat}),
    )
    assert provider.complete_json("s", [{"role": "user", "content": "x"}], {"type": "object"}) == {
        "a": 2
    }
    assert len(bodies) == 2 and "response_format" not in bodies[1]
