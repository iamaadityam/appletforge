"""Cross-cutting pieces: licensing, logging, metrics, service wiring."""

import json
import logging

import pytest
from prometheus_client import REGISTRY

from appletforge.config import Settings
from appletforge.integration.licenses import classify, license_warning
from appletforge.logging_setup import JsonFormatter
from appletforge.services import build_services

from .conftest import FakeLLM


@pytest.mark.parametrize(
    ("spdx", "kind"),
    [
        ("MIT", "permissive"),
        ("Apache-2.0", "permissive"),
        ("MPL-2.0", "weak-copyleft"),
        ("GPL-3.0", "strong-copyleft"),
        ("AGPL-3.0", "strong-copyleft"),
        (None, "none"),
        ("Custom-1.0", "other"),
    ],
)
def test_license_classification(spdx, kind):
    assert classify(spdx) == kind
    warning = license_warning(spdx)
    assert (warning is None) == (kind == "permissive")


def test_json_formatter_includes_extra_fields():
    record = logging.LogRecord(
        "appletforge.x", logging.INFO, __file__, 1, "hello %s", ("you",), None
    )
    record.repo = "a/b"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["msg"] == "hello you"
    assert payload["level"] == "INFO"
    assert payload["repo"] == "a/b"


def test_llm_metrics_are_recorded():
    before = REGISTRY.get_sample_value(
        "appletforge_llm_requests_total",
        {"provider": "fake", "model": "fake-model", "outcome": "ok"},
    )
    FakeLLM(["hi"]).complete("s", [{"role": "user", "content": "x"}])
    after = REGISTRY.get_sample_value(
        "appletforge_llm_requests_total",
        {"provider": "fake", "model": "fake-model", "outcome": "ok"},
    )
    assert (after or 0) == (before or 0) + 1


def test_build_services_wires_everything(tmp_path):
    settings = Settings(
        _env_file=None,
        metrics_enabled=False,
        workspace_root=tmp_path / "ws",
        anthropic_api_key="test-key",
        tinyfish_api_key="",
    )
    svc = build_services(settings)
    assert (tmp_path / "ws").is_dir()
    assert svc.llm.name == "anthropic"
    assert svc.tinyfish.enabled is False
    assert svc.engine.discovery is svc.discovery
