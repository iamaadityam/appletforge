"""Composition root: wires settings into concrete clients (dependency injection)."""

from __future__ import annotations

from dataclasses import dataclass

from appletforge.config import Settings
from appletforge.discovery.service import DiscoveryService
from appletforge.integration.engine import IntegrationEngine
from appletforge.llm.base import LLMProvider
from appletforge.llm.factory import build_provider
from appletforge.logging_setup import configure_logging
from appletforge.metrics import start_metrics_server
from appletforge.sources.github import GitHubClient
from appletforge.sources.tinyfish import TinyFishClient


@dataclass
class Services:
    settings: Settings
    llm: LLMProvider
    github: GitHubClient
    tinyfish: TinyFishClient
    discovery: DiscoveryService
    engine: IntegrationEngine

    def health(self) -> dict[str, tuple[bool, str]]:
        return {
            f"LLM ({self.llm.name}: {self.llm.model})": self.llm.health(),
            "GitHub API": self.github.health(),
            "TinyFish": self.tinyfish.health(),
        }


def build_services(settings: Settings) -> Services:
    configure_logging(settings.log_level, settings.log_json)
    if settings.metrics_enabled:
        start_metrics_server(settings.metrics_port)
    settings.workspace_root.mkdir(parents=True, exist_ok=True)

    llm = build_provider(settings)
    github = GitHubClient(
        token=settings.secret("github_token"),
        api_url=settings.github_api_url,
        timeout=settings.http_timeout_seconds,
    )
    tinyfish = TinyFishClient(
        settings.secret("tinyfish_api_key"),
        search_url=settings.tinyfish_search_url,
        fetch_url=settings.tinyfish_fetch_url,
        agent_url=settings.tinyfish_agent_url,
        timeout=settings.http_timeout_seconds,
    )
    discovery = DiscoveryService(github, tinyfish, llm)
    engine = IntegrationEngine(
        llm,
        github,
        tinyfish,
        discovery,
        max_source_files=settings.max_source_files,
        max_source_file_bytes=settings.max_source_file_bytes,
        max_target_files=settings.max_target_files,
    )
    return Services(settings, llm, github, tinyfish, discovery, engine)
