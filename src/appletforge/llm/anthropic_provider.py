"""Hosted Claude via the official Anthropic SDK."""

from __future__ import annotations

from typing import Any

import anthropic

from appletforge.llm.base import ChatMessage, LLMError, LLMProvider, LLMRefusalError, LLMResponse

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(
        self,
        *,
        model: str,
        max_tokens: int,
        api_key: str | None = None,
        effort: str = "high",
        timeout: float = 600.0,
        refusal_fallback: bool = True,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        super().__init__(model, max_tokens)
        self.effort = effort
        self.refusal_fallback = refusal_fallback
        # With no key the SDK resolves ANTHROPIC_API_KEY / `ant auth login` itself.
        self.client = client or anthropic.Anthropic(api_key=api_key, timeout=timeout)

    def _complete(
        self,
        system: str,
        messages: list[ChatMessage],
        json_schema: dict[str, Any] | None,
        max_tokens: int,
    ) -> LLMResponse:
        output_config: dict[str, Any] = {"effort": self.effort}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}

        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "output_config": output_config,
        }
        # Streaming keeps long code-generation calls clear of HTTP timeouts.
        message: Any  # beta and GA endpoints return structurally identical messages
        try:
            if self.refusal_fallback:
                with self.client.beta.messages.stream(
                    **params, betas=[FALLBACK_BETA], fallbacks="default"
                ) as stream:
                    message = stream.get_final_message()
            else:
                with self.client.messages.stream(**params) as stream:
                    message = stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise LLMError(
                "Anthropic rejected the credentials: set ANTHROPIC_API_KEY or run `ant auth login`."
            ) from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMError(f"Anthropic permission denied: {exc.message}") from exc
        except anthropic.NotFoundError as exc:
            raise LLMError(f"Unknown Anthropic model '{self.model}'.") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Anthropic rate limit hit, retry in a minute.") from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(f"Anthropic rejected the request: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Could not reach the Anthropic API (network).") from exc

        if message.stop_reason == "refusal":
            raise LLMRefusalError("The model declined this request.")
        if message.stop_reason == "max_tokens":
            raise LLMError("The model ran out of output tokens; ask for a smaller change.")

        text = "".join(block.text for block in message.content if block.type == "text")
        return LLMResponse(
            text=text,
            model=message.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            stop_reason=message.stop_reason,
        )

    def health(self) -> tuple[bool, str]:
        try:
            info = self.client.models.retrieve(self.model)
        except anthropic.AuthenticationError:
            return False, "no valid Anthropic credentials"
        except anthropic.NotFoundError:
            return False, f"model {self.model} not found"
        except anthropic.APIConnectionError:
            return False, "cannot reach api.anthropic.com"
        except anthropic.APIStatusError as exc:
            return False, f"HTTP {exc.status_code}"
        return True, f"{info.display_name} reachable"
