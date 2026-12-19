import httpx

from appletforge.discovery.service import DiscoveryService
from appletforge.models import RepoSource, SearchQuery
from appletforge.sources.github import GitHubClient
from appletforge.sources.tinyfish import TinyFishClient

from .conftest import mock_transport


def api_repo(name, stars=100, language="Python", topics=("fastapi",)):
    return {
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": "todo api",
        "stargazers_count": stars,
        "language": language,
        "topics": list(topics),
        "license": {"spdx_id": "MIT"},
        "pushed_at": "2026-12-01T00:00:00Z",
        "default_branch": "main",
    }


def build(routes, tinyfish_key="k"):
    transport = mock_transport(routes)
    gh = GitHubClient(transport=transport)
    tf = TinyFishClient(tinyfish_key, transport=transport)
    return DiscoveryService(gh, tf)


def test_search_merges_github_and_tinyfish():
    routes = {
        "api.github.com/search/repositories": {"items": [api_repo("a/todo-fastapi", 500)]},
        "api.search.tinyfish.ai": {
            "results": [
                {"url": "https://github.com/a/todo-fastapi", "title": "dup"},
                {"url": "https://github.com/b/fastapi-todo/blob/main/app.py", "title": "new"},
                {"url": "https://dev.to/some-post", "title": "not a repo"},
            ]
        },
        "api.github.com/repos/b/fastapi-todo": api_repo("b/fastapi-todo", 50),
    }
    svc = build(routes)
    result = svc.search(SearchQuery(feature="todo api", stack=["FastAPI"], min_stars=10))
    names = [r.full_name for r in result.repos]
    assert names == ["a/todo-fastapi", "b/fastapi-todo"]
    assert set(result.repos[0].sources) == {RepoSource.GITHUB_API, RepoSource.TINYFISH_SEARCH}
    assert result.repos[1].sources == [RepoSource.TINYFISH_SEARCH]
    assert result.warnings == []


def test_search_without_tinyfish_warns_and_filters():
    routes = {
        "api.github.com/search/repositories": {
            "items": [api_repo("a/big", 500), api_repo("a/tiny", 1)]
        },
    }
    svc = build(routes, tinyfish_key=None)
    result = svc.search(SearchQuery(feature="todo", stack=["Python"], min_stars=10))
    assert [r.full_name for r in result.repos] == ["a/big"]
    assert any("TINYFISH_API_KEY" in w for w in result.warnings)


def test_search_survives_tinyfish_outage():
    routes = {
        "api.github.com/search/repositories": {"items": [api_repo("a/big", 500)]},
        "api.search.tinyfish.ai": httpx.Response(401, json={"error": {"message": "bad key"}}),
    }
    result = build(routes).search(SearchQuery(feature="todo", min_stars=1))
    assert [r.full_name for r in result.repos] == ["a/big"]
    assert any("TinyFish search failed" in w for w in result.warnings)


def test_scrape_list_extracts_repo_links():
    routes = {
        "api.fetch.tinyfish.ai": {
            "results": [
                {
                    "url": "https://github.com/awesome/list",
                    "final_url": "https://github.com/awesome/list",
                    "title": "Awesome",
                    "text": "...",
                    "links": [
                        "https://github.com/c/todo-app",
                        "https://github.com/topics/todo",
                        "https://example.com",
                    ],
                }
            ],
            "errors": [],
        },
        "api.github.com/repos/c/todo-app": api_repo("c/todo-app", 99),
    }
    result = build(routes).scrape_list(
        "https://github.com/awesome/list", SearchQuery(feature="todo", min_stars=1)
    )
    assert [r.full_name for r in result.repos] == ["c/todo-app"]
