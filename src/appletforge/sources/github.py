"""GitHub REST API client (search, repo metadata, trees, raw files)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from appletforge.logging_setup import get_logger
from appletforge.metrics import track_external
from appletforge.models import RepoInfo, RepoSource
from appletforge.sources.http import SourceError, retry_transient

log = get_logger("github")

REPO_URL_RE = re.compile(
    r"github\.com/(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/(?P<repo>[A-Za-z0-9._-]{1,100})",
    re.IGNORECASE,
)
_NOT_REPOS = {
    "topics", "collections", "trending", "features", "marketplace", "orgs", "sponsors",
    "settings", "login", "about", "pricing", "enterprise", "search", "explore", "apps",
    "site", "readme", "customer-stories", "security", "team", "events", "github",
}  # fmt: skip


def parse_repo_url(url: str) -> str | None:
    """Return ``owner/repo`` for a github.com repository URL, else ``None``."""
    m = REPO_URL_RE.search(url)
    if not m:
        return None
    owner, repo = m.group("owner"), m.group("repo")
    repo = repo.removesuffix(".git")
    if owner.lower() in _NOT_REPOS or not repo or repo.startswith("."):
        return None
    return f"{owner}/{repo}"


def _repo_from_api(item: dict[str, Any], source: RepoSource) -> RepoInfo:
    lic = item.get("license") or {}
    updated = item.get("pushed_at") or item.get("updated_at")
    return RepoInfo(
        full_name=item["full_name"],
        html_url=item["html_url"],
        description=item.get("description") or "",
        stars=item.get("stargazers_count", 0),
        forks=item.get("forks_count", 0),
        language=item.get("language"),
        topics=item.get("topics") or [],
        license_spdx=lic.get("spdx_id")
        if lic.get("spdx_id") not in (None, "NOASSERTION")
        else None,
        updated_at=datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None,
        default_branch=item.get("default_branch") or "main",
        archived=bool(item.get("archived")),
        sources=[source],
    )


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        api_url: str = "https://api.github.com",
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "appletforge",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.authenticated = bool(token)
        self.http = httpx.Client(
            base_url=api_url, headers=headers, timeout=timeout, transport=transport,
            follow_redirects=True,
        )  # fmt: skip
        raw_headers = {"User-Agent": "appletforge"}
        if token:
            raw_headers["Authorization"] = f"Bearer {token}"
        self.raw = httpx.Client(
            base_url="https://raw.githubusercontent.com", headers=raw_headers,
            timeout=timeout, transport=transport, follow_redirects=True,
        )  # fmt: skip

    # -- low level -----------------------------------------------------------
    @retry_transient
    def _get(self, path: str, **kwargs: Any) -> httpx.Response:
        with track_external("github"):
            r = self.http.get(path, **kwargs)
            if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
                raise SourceError(
                    "GitHub API rate limit reached. Set GITHUB_TOKEN to raise it to 5000 req/h."
                )
            r.raise_for_status()
            return r

    # -- search ------------------------------------------------------------------
    def search_repositories(self, q: str, per_page: int = 30) -> list[RepoInfo]:
        log.info("github search", extra={"q": q})
        try:
            r = self._get(
                "/search/repositories",
                params={"q": q, "sort": "stars", "order": "desc", "per_page": min(per_page, 100)},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 422:  # query GitHub cannot parse
                log.warning("github rejected query", extra={"q": q})
                return []
            raise SourceError(f"GitHub search failed: HTTP {exc.response.status_code}") from exc
        return [_repo_from_api(i, RepoSource.GITHUB_API) for i in r.json().get("items", [])]

    def get_repo(self, full_name: str, source: RepoSource = RepoSource.GITHUB_API) -> RepoInfo:
        try:
            r = self._get(f"/repos/{full_name}")
        except httpx.HTTPStatusError as exc:
            raise SourceError(f"{full_name}: HTTP {exc.response.status_code}") from exc
        return _repo_from_api(r.json(), source)

    # -- content -------------------------------------------------------------------
    def get_tree(self, full_name: str, ref: str) -> list[dict[str, Any]]:
        """All blobs in the repo: ``[{path, size}]``."""
        try:
            r = self._get(
                f"/repos/{full_name}/git/trees/{quote(ref, safe='')}", params={"recursive": "1"}
            )
        except httpx.HTTPStatusError as exc:
            raise SourceError(
                f"cannot list files of {full_name}: HTTP {exc.response.status_code}"
            ) from exc
        data = r.json()
        if data.get("truncated"):
            log.warning("tree truncated by GitHub", extra={"repo": full_name})
        return [
            {"path": e["path"], "size": e.get("size", 0)}
            for e in data.get("tree", [])
            if e.get("type") == "blob"
        ]

    @retry_transient
    def get_file(self, full_name: str, ref: str, path: str) -> str:
        with track_external("github_raw"):
            r = self.raw.get(f"/{full_name}/{quote(ref, safe='')}/{quote(path)}")
            r.raise_for_status()
        return r.text

    def get_readme(self, full_name: str) -> str:
        try:
            r = self._get(
                f"/repos/{full_name}/readme", headers={"Accept": "application/vnd.github.raw"}
            )
        except (httpx.HTTPStatusError, SourceError):
            return ""
        return r.text

    def rate_limit(self) -> dict[str, Any]:
        return self._get("/rate_limit").json().get("resources", {})

    def health(self) -> tuple[bool, str]:
        try:
            core = self.rate_limit().get("core", {})
        except Exception as exc:
            return False, f"unreachable: {exc}"
        mode = "token" if self.authenticated else "anonymous"
        return True, f"{mode}, {core.get('remaining')}/{core.get('limit')} requests left"
