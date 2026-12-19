"""Local models through Ollama's native REST API (https://ollama.com)."""

from __future__ import annotations

from typing import Any

import httpx

from appletforge.llm.base import ChatMessage, LLMError, LLMProvider, LLMResponse


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(
        self,
        *,
        model: str,
        max_tokens: int,
        base_url: str = "http://localhost:11434",
        timeout: float = 600.0,
        num_ctx: int = 32768,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(model, max_tokens)
        self.num_ctx = num_ctx
        self.http = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout, transport=transport
        )

    def _complete(
        self,
        system: str,
        messages: list[ChatMessage],
        json_schema: dict[str, Any] | None,
        max_tokens: int,
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "options": {"num_predict": max_tokens, "num_ctx": self.num_ctx},
        }
        if json_schema is not None:
            body["format"] = json_schema  # Ollama >= 0.5 structured outputs
        try:
            r = self.http.post("/api/chat", json=body)
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"Ollama HTTP {exc.response.status_code}: {exc.response.text}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Cannot reach Ollama at {self.http.base_url}: {exc}") from exc
        data = r.json()
        return LLMResponse(
            text=data.get("message", {}).get("content", ""),
            model=data.get("model", self.model),
            input_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
            stop_reason=data.get("done_reason"),
        )

    def health(self) -> tuple[bool, str]:
        try:
            r = self.http.get("/api/tags", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            return False, f"Ollama unreachable: {exc}"
        names = {m.get("name") for m in r.json().get("models", [])}
        if self.model in names or f"{self.model}:latest" in names:
            return True, f"{self.model} available locally"
        return False, f"model not pulled; run `ollama pull {self.model}`"
