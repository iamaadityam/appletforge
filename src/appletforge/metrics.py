"""Prometheus metrics.

Exposed on ``METRICS_PORT`` (default 9108) and scraped by the Prometheus
service in docker-compose / the ServiceMonitor-style annotations in k8s.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import Counter, Histogram, start_http_server

from appletforge.logging_setup import get_logger

log = get_logger("metrics")

LLM_REQUESTS = Counter(
    "appletforge_llm_requests_total", "LLM calls", ["provider", "model", "outcome"]
)
LLM_LATENCY = Histogram(
    "appletforge_llm_request_seconds",
    "LLM call latency",
    ["provider"],
    buckets=(0.5, 1, 2, 5, 10, 20, 40, 80, 160, 320, 600),
)
LLM_TOKENS = Counter("appletforge_llm_tokens_total", "Tokens used", ["provider", "direction"])

EXTERNAL_CALLS = Counter(
    "appletforge_external_calls_total", "Calls to GitHub / TinyFish", ["service", "outcome"]
)
EXTERNAL_LATENCY = Histogram(
    "appletforge_external_call_seconds", "External call latency", ["service"]
)

SEARCHES = Counter("appletforge_searches_total", "Applet discovery searches", ["outcome"])
INTEGRATIONS = Counter(
    "appletforge_integrations_total", "Integration runs", ["outcome"]
)  # applied | dry_run | failed | reverted
FILES_CHANGED = Counter("appletforge_files_changed_total", "Files written by integrations")

_server_lock = threading.Lock()
_server_started = False


def start_metrics_server(port: int) -> bool:
    """Start the exporter once per process (Streamlit re-imports pages often)."""
    global _server_started
    with _server_lock:
        if _server_started:
            return False
        try:
            start_http_server(port)
        except OSError as exc:  # port already bound, e.g. a second Streamlit worker
            log.warning("metrics server not started on :%s (%s)", port, exc)
            _server_started = True
            return False
        _server_started = True
        log.info("prometheus metrics on :%s/metrics", port)
        return True


@contextmanager
def track_external(service: str) -> Iterator[None]:
    start = time.perf_counter()
    try:
        yield
    except Exception:
        EXTERNAL_CALLS.labels(service, "error").inc()
        raise
    else:
        EXTERNAL_CALLS.labels(service, "ok").inc()
    finally:
        EXTERNAL_LATENCY.labels(service).observe(time.perf_counter() - start)
