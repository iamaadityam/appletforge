import json

import httpx
import pytest

from appletforge.models import RepoSource
from appletforge.sources.github import GitHubClient, parse_repo_url
from appletforge.sources.http import SourceError
from appletforge.sources.tinyfish import TinyFishClient

from .conftest import mock_transport

API_REPO = {
    "full_name": "acme/kanban",
    "html_url": "https://github.com/acme/kanban",
    "description": "Kanban board",
    "stargazers_count": 321,
    "forks_count": 12,
    "language": "TypeScript",
    "topics": ["react", "kanban"],
    "license": {"spdx_id": "MIT"},
    "pushed_at": "2026-11-01T10:00:00Z",
    "default_branch": "main",
    "archived": False,
}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/acme/kanban", "acme/kanban"),
        ("https://github.com/acme/kanban.git", "acme/kanban"),
        ("https://github.com/acme/kanban/tree/main/src", "acme/kanban"),
        ("http://www.github.com/Acme-Org/my.repo?tab=readme", "Acme-Org/my.repo"),
        ("https://github.com/topics/kanban", None),
        ("https://github.com/acme", None),
        ("https://gitlab.com/acme/kanban", None),
    ],
)
def test_parse_repo_url(url, expected):
    assert parse_repo_url(url) == expected


def test_github_search_maps_fields():
    seen = {}

    def search(request: httpx.Request) -> httpx.Response:
        seen["q"] = request.url.params["q"]
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"items": [API_REPO]})

    gh = GitHubClient(token="t0k", transport=mock_transport({"api.github.com/search": search}))
    [repo] = gh.search_repositories("kanban language:TypeScript")
    assert seen == {"q": "kanban language:TypeScript", "auth": "Bearer t0k"}
    assert repo.full_name == "acme/kanban"
    assert repo.license_spdx == "MIT"
    assert repo.sources == [RepoSource.GITHUB_API]
    assert repo.updated_at is not None and repo.updated_at.year == 2026


def test_github_422_returns_empty():
    gh = GitHubClient(
        transport=mock_transport({"api.github.com/search": httpx.Response(422, json={})})
    )
    assert gh.search_repositories("bad:::query") == []


def test_github_rate_limit_message():
    limited = httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})
    gh = GitHubClient(transport=mock_transport({"api.github.com/search": limited}))
    with pytest.raises(SourceError, match="GITHUB_TOKEN"):
        gh.search_repositories("x")


def test_github_tree_and_raw_file():
    gh = GitHubClient(
        transport=mock_transport(
            {
                "api.github.com/repos/acme/kanban/git/trees/main": {
                    "tree": [
                        {"path": "src/Board.tsx", "type": "blob", "size": 100},
                        {"path": "src", "type": "tree"},
                    ]
                },
                "raw.githubusercontent.com/acme/kanban/main/src/Board.tsx": "export {}",
            }
        )
    )
    assert gh.get_tree("acme/kanban", "main") == [{"path": "src/Board.tsx", "size": 100}]
    assert gh.get_file("acme/kanban", "main", "src/Board.tsx") == "export {}"


# -- TinyFish -------------------------------------------------------------------------------


def test_tinyfish_disabled_without_key():
    tf = TinyFishClient(None)
    assert not tf.enabled
    with pytest.raises(SourceError, match="TINYFISH_API_KEY"):
        tf.search("x")


def test_tinyfish_search_params_and_parsing():
    seen = {}

    def search(request: httpx.Request) -> httpx.Response:
        seen["params"] = dict(request.url.params)
        seen["key"] = request.headers["x-api-key"]
        return httpx.Response(
            200,
            json={
                "query": "q",
                "results": [
                    {"position": 1, "title": "Kanban", "url": "https://github.com/a/b",
                     "snippet": "s", "site_name": "github.com"},
                ],
                "total_results": 1,
                "page": 0,
            },
        )  # fmt: skip

    tf = TinyFishClient("tf-key", transport=mock_transport({"api.search.tinyfish.ai": search}))
    [hit] = tf.search("kanban", purpose="find repos", include_domains=["github.com"])
    assert hit.url == "https://github.com/a/b"
    assert seen["key"] == "tf-key"
    assert seen["params"]["include_domains"] == "github.com"
    assert seen["params"]["purpose"] == "find repos"


def test_tinyfish_fetch_body_and_errors():
    seen = {}

    def fetch(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://x.dev", "final_url": "https://x.dev/", "title": "X",
                     "text": "# Hello", "links": ["https://github.com/a/b"]},
                ],
                "errors": [{"url": "https://bad.dev", "error": "timeout"}],
            },
        )  # fmt: skip

    tf = TinyFishClient("k", transport=mock_transport({"api.fetch.tinyfish.ai": fetch}))
    [page] = tf.fetch(["https://x.dev", "https://bad.dev"], links=True)
    assert seen["format"] == "markdown" and seen["links"] is True
    assert page.text == "# Hello" and page.links == ["https://github.com/a/b"]


def test_tinyfish_http_errors_are_friendly():
    tf = TinyFishClient(
        "k",
        transport=mock_transport(
            {"api.fetch.tinyfish.ai": httpx.Response(402, json={"error": {"message": "pay"}})}
        ),
    )
    with pytest.raises(SourceError, match="credits"):
        tf.fetch(["https://x.dev"])


def test_tinyfish_agent_completed_and_failed():
    ok = {"run_id": "r", "status": "COMPLETED", "result": {"summary": "hi"}, "error": None}
    tf = TinyFishClient("k", transport=mock_transport({"agent.tinyfish.ai": ok}))
    assert tf.run_agent("https://github.com/a/b", "summarize") == {"summary": "hi"}

    failed = {"run_id": "r", "status": "FAILED", "result": None,
              "error": {"message": "blocked", "category": "AGENT_FAILURE"}}  # fmt: skip
    tf = TinyFishClient("k", transport=mock_transport({"agent.tinyfish.ai": failed}))
    with pytest.raises(SourceError, match="blocked"):
        tf.run_agent("https://github.com/a/b", "summarize")
