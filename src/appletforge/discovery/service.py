"""Applet discovery: fan out to GitHub + TinyFish, merge, filter and rank."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from appletforge.discovery.stack import (
    Tech,
    build_github_queries,
    passes_filters,
    rank_repos,
    resolve_stack,
)
from appletforge.llm.base import LLMProvider
from appletforge.logging_setup import get_logger
from appletforge.metrics import SEARCHES
from appletforge.models import RepoInfo, RepoSource, SearchQuery
from appletforge.sources.github import GitHubClient, parse_repo_url
from appletforge.sources.http import SourceError
from appletforge.sources.tinyfish import TinyFishClient

log = get_logger("discovery")

MAX_ENRICH = 8


@dataclass
class DiscoveryResult:
    repos: list[RepoInfo]
    queries: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stack: list[Tech] = field(default_factory=list)


class DiscoveryService:
    def __init__(
        self, github: GitHubClient, tinyfish: TinyFishClient, llm: LLMProvider | None = None
    ) -> None:
        self.github = github
        self.tinyfish = tinyfish
        self.llm = llm

    # -- helpers -------------------------------------------------------------
    @staticmethod
    def _merge(pool: dict[str, RepoInfo], repo: RepoInfo) -> None:
        key = repo.full_name.lower()
        if key in pool:
            for src in repo.sources:
                if src not in pool[key].sources:
                    pool[key].sources.append(src)
        else:
            pool[key] = repo

    def _enrich(
        self, names: list[str], source: RepoSource, pool: dict[str, RepoInfo], warnings: list[str]
    ) -> None:
        """Fetch metadata for repos found outside the GitHub search API."""
        new: list[str] = []
        for name in names:
            key = name.lower()
            if key in pool:
                if source not in pool[key].sources:
                    pool[key].sources.append(source)
            else:
                new.append(name)
        todo = new[:MAX_ENRICH]
        if len(new) > MAX_ENRICH:
            warnings.append(
                f"{len(new)} extra repos found on the web; enriched the first {MAX_ENRICH}."
            )

        def one(name: str) -> RepoInfo | None:
            try:
                return self.github.get_repo(name, source)
            except SourceError as exc:
                log.info("skip repo", extra={"repo": name, "reason": str(exc)})
                return None

        with ThreadPoolExecutor(max_workers=4) as pool_exec:
            for repo in pool_exec.map(one, todo):
                if repo:
                    self._merge(pool, repo)

    def _tinyfish_repos(self, query: SearchQuery, stack: list[Tech]) -> list[str]:
        stack_txt = " ".join(t.label for t in stack)
        hits = self.tinyfish.search(
            f"{query.feature} {stack_txt} open source github repository",
            purpose=f"Find GitHub repositories that implement '{query.feature}' "
            f"using {stack_txt or 'any stack'}, to reuse their code.",
            include_domains=["github.com"],
        )
        names = [parse_repo_url(h.url) for h in hits]
        return list(dict.fromkeys(n for n in names if n))

    # -- public API ------------------------------------------------------------------
    def search(self, query: SearchQuery) -> DiscoveryResult:
        stack = resolve_stack(query.stack)
        queries = build_github_queries(query, stack)
        pool: dict[str, RepoInfo] = {}
        warnings: list[str] = []

        for q in queries:
            try:
                for repo in self.github.search_repositories(q, per_page=30):
                    self._merge(pool, repo)
            except SourceError as exc:
                warnings.append(str(exc))
                break

        if query.use_tinyfish:
            if not self.tinyfish.enabled:
                warnings.append("TinyFish web search skipped: TINYFISH_API_KEY is not set.")
            else:
                try:
                    names = self._tinyfish_repos(query, stack)
                    self._enrich(names, RepoSource.TINYFISH_SEARCH, pool, warnings)
                except SourceError as exc:
                    warnings.append(f"TinyFish search failed: {exc}")

        candidates = [r for r in pool.values() if passes_filters(r, query)]
        ranked = rank_repos(candidates, query, stack)[: query.max_results]
        SEARCHES.labels("ok" if ranked else "empty").inc()
        log.info("search done", extra={"feature": query.feature, "found": len(ranked)})
        return DiscoveryResult(ranked, queries, warnings, stack)

    def scrape_list(self, url: str, query: SearchQuery) -> DiscoveryResult:
        """Pull repos out of a curated page (awesome-list, blog post) via TinyFetch."""
        stack = resolve_stack(query.stack)
        pages = self.tinyfish.fetch(
            [url], links=True, purpose=f"collect GitHub repositories about {query.feature}"
        )
        names: list[str] = []
        for page in pages:
            names += [n for n in map(parse_repo_url, page.links) if n]
        names = list(dict.fromkeys(names))
        pool: dict[str, RepoInfo] = {}
        warnings: list[str] = [] if names else ["No GitHub repository links found on that page."]
        # Rank cheaply on the URL itself first so enrichment spends calls on likely hits.
        kw = query.feature.lower().split()
        names.sort(key=lambda n: -sum(k in n.lower() for k in kw))
        self._enrich(names, RepoSource.TINYFISH_SEARCH, pool, warnings)
        candidates = [r for r in pool.values() if passes_filters(r, query)]
        ranked = rank_repos(candidates, query, stack)[: query.max_results]
        return DiscoveryResult(ranked, [f"links on {url}"], warnings, stack)

    def scout(self, repo: RepoInfo) -> dict[str, Any]:
        """Let a TinyFish browser agent read the repo page and summarize it."""
        schema = {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "features": {"type": "array", "items": {"type": "string"}},
                "setup_steps": {"type": "array", "items": {"type": "string"}},
                "demo_url": {"type": "string"},
            },
            "required": ["summary", "features"],
        }
        return self.tinyfish.run_agent(
            repo.html_url,
            "Read this GitHub repository page and its README. Return a one-paragraph summary, "
            "the list of user-facing features, the setup/run steps, and a live demo URL if one "
            "is linked.",
            output_schema=schema,
        )

    def assess_fit(self, repo: RepoInfo, query: SearchQuery) -> str:
        """LLM review of how well a repo matches the requested feature + stack."""
        if self.llm is None:
            raise RuntimeError("no LLM configured")
        readme = ""
        if self.tinyfish.enabled:
            try:
                pages = self.tinyfish.fetch([repo.html_url], purpose="read the README")
                readme = pages[0].text if pages else ""
            except SourceError:
                readme = ""
        readme = readme or self.github.get_readme(repo.full_name)
        system = (
            "You review open-source repositories for developers who want to reuse their code. "
            "Be concrete and brief. Use Markdown with these headings: Fit, What you can reuse, "
            "Stack match, Risks (license, maintenance, complexity)."
        )
        user = (
            f"Wanted feature: {query.feature}\n"
            f"Required stack: {', '.join(query.stack) or 'any'}\n\n"
            f"Repository: {repo.full_name} ({repo.html_url})\nLanguage: {repo.language}\n"
            f"Topics: {', '.join(repo.topics)}\nLicense: {repo.license_spdx or 'none declared'}\n"
            f"Stars: {repo.stars}\nDescription: {repo.description}\n\nREADME:\n{readme[:40000]}"
        )
        return self.llm.complete(system, [{"role": "user", "content": user}], max_tokens=4000).text
