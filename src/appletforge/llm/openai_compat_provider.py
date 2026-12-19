"""Local inference servers that expose ``/v1/chat/completions``.

Covers LM Studio, vLLM, llama.cpp ``server``, LocalAI, text-generation-webui
and similar self-hosted runtimes. Talks plain HTTP so no extra SDK is needed.
"""

from __future__ import annotations

from typing import Any

import httpx

from appletforge.llm.base import ChatMessage, LLMError, LLMProvider, LLMResponse


class OpenAICompatProvider(LLMProvider):
    name = "openai_compat"

    def __init__(
        self,
        *,
        model: str,
        max_tokens: int,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 600.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(model, max_tokens)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.http = httpx.Client(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport
        )

    def _post(self, body: dict[str, Any]) -> httpx.Response:
        try:
            return self.http.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise LLMError(
                f"Cannot reach local model server at {self.http.base_url}: {exc}"
            ) from exc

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
            "max_tokens": max_tokens,
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": json_schema},
            }
        r = self._post(body)
        if r.status_code == 400 and "response_format" in body:
            # Older servers do not support schemas; fall back to prompt-only JSON.
            body.pop("response_format")
            r = self._post(body)
        if r.is_error:
            raise LLMError(f"Local model server HTTP {r.status_code}: {r.text[:500]}")
        data = r.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=(choice.get("message") or {}).get("content") or "",
            model=data.get("model", self.model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            stop_reason=choice.get("finish_reason"),
        )

    def health(self) -> tuple[bool, str]:
        try:
            r = self.http.get("/models", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            return False, f"server unreachable: {exc}"
        ids = [m.get("id") for m in r.json().get("data", [])]
        return True, f"server up, models: {', '.join(filter(None, ids)) or 'none listed'}"
