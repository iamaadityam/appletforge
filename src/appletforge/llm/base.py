"""Provider-agnostic LLM interface.

The rest of the application only talks to :class:`LLMProvider`. Moving from
the hosted Claude API to a local model (Ollama, LM Studio, vLLM ...) is a
configuration change (``LLM_PROVIDER``), not a code change.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from appletforge.llm.jsonutil import extract_json
from appletforge.logging_setup import get_logger
from appletforge.metrics import LLM_LATENCY, LLM_REQUESTS, LLM_TOKENS

log = get_logger("llm")


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str | None = None


class LLMError(RuntimeError):
    """Any failure talking to a model, with a message safe to show users."""


class LLMRefusalError(LLMError):
    """The model declined the request."""


class LLMProvider(ABC):
    name: str = "base"

    def __init__(self, model: str, max_tokens: int) -> None:
        self.model = model
        self.max_tokens = max_tokens

    # -- to implement ----------------------------------------------------------
    @abstractmethod
    def _complete(
        self,
        system: str,
        messages: list[ChatMessage],
        json_schema: dict[str, Any] | None,
        max_tokens: int,
    ) -> LLMResponse: ...

    @abstractmethod
    def health(self) -> tuple[bool, str]:
        """Cheap connectivity check used by the Settings page and readiness probe."""

    # -- public API ----------------------------------------------------------
    def complete(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        try:
            resp = self._complete(system, messages, json_schema, max_tokens or self.max_tokens)
        except LLMError:
            LLM_REQUESTS.labels(self.name, self.model, "error").inc()
            raise
        except Exception as exc:
            LLM_REQUESTS.labels(self.name, self.model, "error").inc()
            raise LLMError(f"{self.name} call failed: {exc}") from exc
        finally:
            LLM_LATENCY.labels(self.name).observe(time.perf_counter() - start)
        LLM_REQUESTS.labels(self.name, self.model, "ok").inc()
        LLM_TOKENS.labels(self.name, "input").inc(resp.input_tokens)
        LLM_TOKENS.labels(self.name, "output").inc(resp.output_tokens)
        log.info(
            "llm call ok",
            extra={
                "provider": self.name,
                "model": resp.model,
                "input_tokens": resp.input_tokens,
                "output_tokens": resp.output_tokens,
                "seconds": round(time.perf_counter() - start, 2),
            },
        )
        return resp

    def complete_json(
        self,
        system: str,
        messages: list[ChatMessage],
        schema: dict[str, Any],
        *,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        resp = self.complete(system, messages, json_schema=schema, max_tokens=max_tokens)
        try:
            data = extract_json(resp.text)
        except ValueError as exc:
            raise LLMError(f"{self.name} returned malformed JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise LLMError(f"{self.name} returned JSON that is not an object")
        return data
