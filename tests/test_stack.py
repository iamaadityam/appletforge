from datetime import UTC, datetime, timedelta

from appletforge.discovery.stack import (
    build_github_queries,
    keywords,
    passes_filters,
    rank_repos,
    resolve_stack,
    stack_score,
)
from appletforge.models import RepoInfo, SearchQuery

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def repo(name, **kw) -> RepoInfo:
    defaults = {"html_url": f"https://github.com/{name}", "updated_at": NOW - timedelta(days=10)}
    return RepoInfo(full_name=name, **{**defaults, **kw})


def test_resolve_stack_aliases_and_unknowns():
    stack = resolve_stack(["Postgres", "next.js", "FastAPI, React", "htmx"])
    keys = [t.key for t in stack]
    assert keys == ["postgresql", "nextjs", "fastapi", "react", "htmx"]
    assert stack[-1].kind == "other"


def test_resolve_stack_dedupes():
    assert [t.key for t in resolve_stack(["python", "Python", "py"])] == ["python"]


def test_keywords_drop_stopwords():
    assert keywords("Add a simple kanban board with drag and drop") == [
        "kanban",
        "board",
        "drag",
        "drop",
    ]


def test_queries_use_language_and_framework_terms():
    q = SearchQuery(feature="kanban board drag drop", stack=["FastAPI", "React"], min_stars=20)
    queries = build_github_queries(q, resolve_stack(q.stack), now=NOW)
    assert queries[0].startswith("kanban board drag drop language:Python stars:>=20")
    assert any(" fastapi " in qq for qq in queries)
    assert any(" react " in qq for qq in queries)
    assert all("archived:false" in qq and "pushed:>=" in qq for qq in queries)
    assert len(queries) == len(set(queries))


def test_stack_score_signals():
    stack = resolve_stack(["Python", "FastAPI", "PostgreSQL"])
    perfect = repo("a/b", language="Python", topics=["fastapi", "postgresql"])
    partial = repo("a/c", language="Python", description="a flask app")
    assert stack_score(perfect, stack) == (1.0, ["Python", "FastAPI", "PostgreSQL"])
    score, matched = stack_score(partial, stack)
    assert matched == ["Python"]
    assert 0.3 < score < 0.5  # python=1, fastapi implied 0.25, postgres 0


def test_rank_prefers_stack_match_over_stars():
    q = SearchQuery(feature="todo app", stack=["Vue"])
    stack = resolve_stack(q.stack)
    popular_wrong = repo("x/todo-react", stars=50_000, language="JavaScript", topics=["react"])
    right = repo("y/todo-vue", stars=40, language="Vue", topics=["vue", "todo"])
    ranked = rank_repos([popular_wrong, right], q, stack, now=NOW)
    assert ranked[0].full_name == "y/todo-vue"


def test_filters():
    q = SearchQuery(feature="todo", min_stars=10, updated_within_days=365)
    assert passes_filters(repo("a/a", stars=11), q, now=NOW)
    assert not passes_filters(repo("a/b", stars=9), q, now=NOW)
    assert not passes_filters(repo("a/c", stars=99, archived=True), q, now=NOW)
    stale = repo("a/d", stars=99, updated_at=NOW - timedelta(days=800))
    assert not passes_filters(stale, q, now=NOW)
