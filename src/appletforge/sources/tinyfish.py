"""TinyFish web data client.

Three TinyFish products are used:

* **TinySearch** (``GET api.search.tinyfish.ai``) finds applets on the open web,
  including repos that GitHub's own search ranks poorly.
* **TinyFetch** (``POST api.fetch.tinyfish.ai``) turns any page (README,
  awesome-list, tutorial, docs) into clean Markdown plus outbound links.
* **TinyAgent** (``POST agent.tinyfish.ai/v1/automation/run``) runs a
  natural-language goal in a real browser for pages that need interaction.

Docs: https://docs.tinyfish.ai
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from appletforge.logging_setup import get_logger
from appletforge.metrics import track_external
from appletforge.sources.http import SourceError, retry_transient

log = get_logger("tinyfish")


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str = ""
    position: int = 0


@dataclass
class FetchedPage:
    url: str
    final_url: str
    title: str
    text: str
    links: list[str] = field(default_factory=list)


class TinyFishClient:
    def __init__(
        self,
        api_key: str | None,
        *,
        search_url: str = "https://api.search.tinyfish.ai/",
        fetch_url: str = "https://api.fetch.tinyfish.ai/",
        agent_url: str = "https://agent.tinyfish.ai/v1/automation/run",
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.enabled = bool(api_key)
        self.search_url = search_url
        self.fetch_url = fetch_url
        self.agent_url = agent_url
        self.http = httpx.Client(
            headers={"X-API-Key": api_key or "", "User-Agent": "appletforge"},
            timeout=timeout,
            transport=transport,
        )

    def _require(self) -> None:
        if not self.enabled:
            raise SourceError("TinyFish is not configured: set TINYFISH_API_KEY.")

    @staticmethod
    def _raise_for(r: httpx.Response, what: str) -> None:
        if r.is_success:
            return
        try:
            msg = r.json().get("error", {}).get("message", r.text)
        except ValueError:
            msg = r.text
        if r.status_code == 401:
            raise SourceError("TinyFish rejected the API key (401).")
        if r.status_code == 402:
            raise SourceError("TinyFish credits exhausted (402).")
        if r.status_code in {429, 500, 502, 503, 504}:
            r.raise_for_status()  # let the retry decorator handle it
        raise SourceError(f"TinyFish {what} failed: HTTP {r.status_code} {msg[:200]}")

    # -- TinySearch --------------------------------------------------------------
    @retry_transient
    def search(
        self,
        query: str,
        *,
        purpose: str | None = None,
        include_domains: list[str] | None = None,
        page: int = 0,
    ) -> list[SearchHit]:
        self._require()
        params: dict[str, Any] = {"query": query[:2000], "page": page}
        if purpose:
            params["purpose"] = purpose[:2000]
        if include_domains:
            params["include_domains"] = ",".join(include_domains)
        with track_external("tinyfish_search"):
            r = self.http.get(self.search_url, params=params)
            self._raise_for(r, "search")
        return [
            SearchHit(
                title=item.get("title", ""),
                url=item.get("url", ""),
                snippet=item.get("snippet", ""),
                position=item.get("position", 0),
            )
            for item in r.json().get("results", [])
        ]

    # -- TinyFetch -----------------------------------------------------------------
    @retry_transient
    def fetch(
        self, urls: list[str], *, purpose: str | None = None, links: bool = False
    ) -> list[FetchedPage]:
        self._require()
        if not urls:
            return []
        body: dict[str, Any] = {"urls": urls[:10], "format": "markdown", "links": links}
        if purpose:
            body["purpose"] = purpose[:2000]
        with track_external("tinyfish_fetch"):
            r = self.http.post(self.fetch_url, json=body)
            self._raise_for(r, "fetch")
        data = r.json()
        for err in data.get("errors", []):
            log.warning(
                "tinyfish fetch error", extra={"url": err.get("url"), "error": err.get("error")}
            )
        return [
            FetchedPage(
                url=res.get("url", ""),
                final_url=res.get("final_url") or res.get("url", ""),
                title=res.get("title") or "",
                text=res.get("text") or "",
                links=res.get("links") or [],
            )
            for res in data.get("results", [])
        ]

    # -- TinyAgent -----------------------------------------------------------------
    def run_agent(
        self,
        url: str,
        goal: str,
        *,
        output_schema: dict[str, Any] | None = None,
        max_steps: int = 40,
        timeout: float = 300.0,
    ) -> dict[str, Any]:
        """Run a browser automation synchronously and return its structured result."""
        self._require()
        body: dict[str, Any] = {
            "url": url,
            "goal": goal,
            "browser_profile": "lite",
            "agent_config": {"max_steps": max_steps},
        }
        if output_schema:
            body["output_schema"] = output_schema
        with track_external("tinyfish_agent"):
            r = self.http.post(self.agent_url, json=body, timeout=timeout)
            self._raise_for(r, "agent run")
        data = r.json()
        if data.get("status") != "COMPLETED" or data.get("result") is None:
            err = data.get("error") or {}
            raise SourceError(
                f"TinyFish agent did not finish: {err.get('message', 'unknown error')}"
            )
        result = data["result"]
        return result if isinstance(result, dict) else {"result": result}

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return False, "TINYFISH_API_KEY not set (discovery falls back to GitHub only)"
        try:
            self.search("github", page=0)
        except Exception as exc:
            return False, str(exc)
        return True, "search API reachable"
