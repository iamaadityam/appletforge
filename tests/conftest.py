from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from appletforge.integration.workspace import Workspace
from appletforge.llm.base import ChatMessage, LLMProvider, LLMResponse


class FakeLLM(LLMProvider):
    """Scripted provider: returns queued responses and records every call."""

    name = "fake"

    def __init__(self, responses: list[Any] | None = None) -> None:
        super().__init__("fake-model", 1000)
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def queue(self, *responses: Any) -> None:
        self.responses.extend(responses)

    def _complete(self, system, messages: list[ChatMessage], json_schema, max_tokens):
        self.calls.append({"system": system, "messages": messages, "schema": json_schema})
        if not self.responses:
            raise AssertionError("FakeLLM ran out of scripted responses")
        nxt = self.responses.pop(0)
        text = nxt if isinstance(nxt, str) else json.dumps(nxt)
        return LLMResponse(text=text, model=self.model, input_tokens=10, output_tokens=20)

    def health(self):
        return True, "fake"


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


Handler = Callable[[httpx.Request], httpx.Response]


def mock_transport(routes: dict[str, Any]) -> httpx.MockTransport:
    """Route by ``"<host><path>"`` prefix; values are JSON, str, or callables."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}{request.url.path}"
        for prefix, value in sorted(routes.items(), key=lambda kv: -len(kv[0])):
            if key.startswith(prefix):
                if callable(value):
                    return value(request)
                if isinstance(value, httpx.Response):
                    return value
                if isinstance(value, str):
                    return httpx.Response(200, text=value)
                return httpx.Response(200, json=value)
        return httpx.Response(404, json={"message": f"no route for {key}"})

    return httpx.MockTransport(handler)


@pytest.fixture
def jail(tmp_path: Path) -> Path:
    root = tmp_path / "workspaces"
    root.mkdir()
    return root


@pytest.fixture
def project(jail: Path) -> Workspace:
    """A small FastAPI project under git."""
    root = jail / "demo"
    root.mkdir()
    (root / "main.py").write_text(
        "from fastapi import FastAPI\n\napp = FastAPI()\n\n\n"
        "@app.get('/')\ndef index():\n    return {'ok': True}\n",
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text("fastapi==0.115.0\nuvicorn\n", encoding="utf-8")
    ws = Workspace(root, jail=jail)
    ws.ensure_git()
    return ws
