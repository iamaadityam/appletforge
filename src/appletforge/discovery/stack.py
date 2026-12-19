"""Tech-stack catalog, query building and repository ranking.

Pure functions with no I/O, so they are fast to unit-test and run in CI.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from appletforge.models import RepoInfo, SearchQuery


@dataclass(frozen=True)
class Tech:
    key: str
    label: str
    kind: str  # language | frontend | backend | database | infra | ai | mobile | ui | other
    aliases: tuple[str, ...] = ()
    github_language: str | None = None
    implies_languages: tuple[str, ...] = ()
    topics: tuple[str, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return (self.key, self.label.lower(), *self.aliases)

    @property
    def search_term(self) -> str:
        return self.key


def _t(key: str, label: str, kind: str, *, aliases: tuple[str, ...] = (), lang: str | None = None,
       implies: tuple[str, ...] = (), topics: tuple[str, ...] = ()) -> Tech:  # fmt: skip
    return Tech(key, label, kind, aliases, lang, implies, topics or (key,))


PY, JS, TS = ("Python",), ("JavaScript", "TypeScript"), ("TypeScript", "JavaScript")

CATALOG: tuple[Tech, ...] = (
    # languages
    _t("python", "Python", "language", aliases=("py",), lang="Python"),
    _t("javascript", "JavaScript", "language", aliases=("js", "node", "nodejs", "node.js"),
       lang="JavaScript", topics=("javascript", "nodejs")),
    _t("typescript", "TypeScript", "language", aliases=("ts",), lang="TypeScript"),
    _t("go", "Go", "language", aliases=("golang",), lang="Go", topics=("go", "golang")),
    _t("rust", "Rust", "language", lang="Rust"),
    _t("java", "Java", "language", lang="Java"),
    _t("kotlin", "Kotlin", "language", lang="Kotlin"),
    _t("csharp", "C#", "language", aliases=("c#", "dotnet", ".net"), lang="C#",
       topics=("csharp", "dotnet")),
    _t("php", "PHP", "language", lang="PHP"),
    _t("ruby", "Ruby", "language", lang="Ruby"),
    _t("dart", "Dart", "language", lang="Dart"),
    _t("swift", "Swift", "language", lang="Swift"),
    # frontend
    _t("react", "React", "frontend", aliases=("reactjs", "react.js"), implies=TS,
       topics=("react", "reactjs")),
    _t("nextjs", "Next.js", "frontend", aliases=("next", "next.js"), implies=TS,
       topics=("nextjs", "next-js")),
    _t("vue", "Vue", "frontend", aliases=("vuejs", "vue.js", "vue3"), implies=TS,
       topics=("vue", "vuejs", "vue3")),
    _t("nuxt", "Nuxt", "frontend", aliases=("nuxtjs",), implies=TS, topics=("nuxt", "nuxtjs")),
    _t("svelte", "Svelte", "frontend", aliases=("sveltekit",), implies=TS,
       topics=("svelte", "sveltekit")),
    _t("angular", "Angular", "frontend", implies=("TypeScript",)),
    _t("tailwind", "Tailwind CSS", "ui", aliases=("tailwindcss",), implies=TS,
       topics=("tailwindcss", "tailwind")),
    # backend
    _t("fastapi", "FastAPI", "backend", implies=PY),
    _t("django", "Django", "backend", implies=PY),
    _t("flask", "Flask", "backend", implies=PY),
    _t("streamlit", "Streamlit", "frontend", implies=PY),
    _t("gradio", "Gradio", "frontend", implies=PY),
    _t("express", "Express", "backend", aliases=("expressjs",), implies=JS,
       topics=("express", "expressjs")),
    _t("nestjs", "NestJS", "backend", aliases=("nest",), implies=("TypeScript",)),
    _t("spring", "Spring Boot", "backend", aliases=("springboot", "spring-boot"),
       implies=("Java", "Kotlin"), topics=("spring-boot", "spring")),
    _t("laravel", "Laravel", "backend", implies=("PHP",)),
    _t("rails", "Ruby on Rails", "backend", aliases=("ruby-on-rails", "ror"), implies=("Ruby",),
       topics=("rails", "ruby-on-rails")),
    _t("gin", "Gin", "backend", implies=("Go",), topics=("gin", "gin-gonic")),
    # databases
    _t("postgresql", "PostgreSQL", "database", aliases=("postgres", "psql", "pg"),
       topics=("postgresql", "postgres")),
    _t("mysql", "MySQL", "database"),
    _t("mongodb", "MongoDB", "database", aliases=("mongo", "mongoose"),
       topics=("mongodb", "mongo")),
    _t("redis", "Redis", "database"),
    _t("sqlite", "SQLite", "database", topics=("sqlite", "sqlite3")),
    _t("supabase", "Supabase", "database"),
    _t("firebase", "Firebase", "database", aliases=("firestore",)),
    # infra
    _t("docker", "Docker", "infra", aliases=("dockerfile", "docker-compose")),
    _t("kubernetes", "Kubernetes", "infra", aliases=("k8s",), topics=("kubernetes", "k8s")),
    _t("terraform", "Terraform", "infra", topics=("terraform", "hcl")),
    _t("githubactions", "GitHub Actions", "infra", aliases=("github-actions", "gha"),
       topics=("github-actions",)),
    # ai
    _t("langchain", "LangChain", "ai", implies=PY),
    _t("pytorch", "PyTorch", "ai", aliases=("torch",), implies=PY),
    _t("openai", "OpenAI API", "ai", aliases=("gpt", "chatgpt")),
    _t("anthropic", "Claude API", "ai", aliases=("claude",), topics=("anthropic", "claude")),
    _t("ollama", "Ollama", "ai"),
    # mobile
    _t("flutter", "Flutter", "mobile", implies=("Dart",)),
    _t("reactnative", "React Native", "mobile", aliases=("react-native", "expo"), implies=TS,
       topics=("react-native", "expo")),
)  # fmt: skip

_INDEX: dict[str, Tech] = {name: tech for tech in CATALOG for name in tech.names}

STOPWORDS = frozenset(
    {
        "a", "an", "and", "app", "application", "applet", "are", "as", "at", "be", "build", "by",
        "for", "from", "in", "into", "is", "it", "of", "on", "or", "that", "the", "this", "to",
        "using", "with", "without", "want", "need", "make", "simple", "basic", "my", "our", "your",
        "me", "i", "we", "like", "some", "feature", "features", "which", "where", "who", "add",
        "implement", "integrate", "create", "support", "please", "can", "could", "would", "should",
        "you", "just", "new", "project", "code",
    }
)  # fmt: skip


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9#+.-]+", "-", text.strip().lower()).strip("-")


def resolve_stack(items: list[str]) -> list[Tech]:
    """Map free-form user input (``"Postgres"``, ``"next.js"``) to catalog entries."""
    seen: dict[str, Tech] = {}
    for raw in items:
        for part in re.split(r"[,/]| \+ ", raw):
            name = part.strip().lower()
            if not name:
                continue
            tech = _INDEX.get(name) or _INDEX.get(_slug(name))
            if tech is None:
                slug = _slug(name)
                tech = Tech(slug, part.strip(), "other", (), None, (), (slug,))
            seen.setdefault(tech.key, tech)
    return list(seen.values())


def keywords(text: str, limit: int = 6) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9+#.-]*", text.lower()) if w not in STOPWORDS]
    out: list[str] = []
    for w in words:
        if w not in out and len(w) > 1:
            out.append(w)
    return out[:limit]


def _qualifiers(query: SearchQuery, now: datetime) -> str:
    parts = [f"stars:>={query.min_stars}"]
    if query.exclude_archived:
        parts.append("archived:false")
    if query.updated_within_days:
        since = (now - timedelta(days=query.updated_within_days)).date().isoformat()
        parts.append(f"pushed:>={since}")
    return " ".join(parts)


def _lang_qualifier(lang: str) -> str:
    return f'language:"{lang}"' if " " in lang else f"language:{lang}"


def build_github_queries(
    query: SearchQuery, stack: list[Tech], now: datetime | None = None
) -> list[str]:
    """A few complementary GitHub search queries (search API allows ~10-30/min)."""
    now = now or datetime.now(UTC)
    kw = keywords(query.feature, limit=4)
    base = " ".join(kw) or query.feature
    quals = _qualifiers(query, now)

    langs = [t.github_language for t in stack if t.github_language]
    if not langs:
        implied = [t.implies_languages[0] for t in stack if t.implies_languages]
        langs = implied[:1]
    lang_q = " ".join(_lang_qualifier(lang) for lang in dict.fromkeys(langs[:3]))

    queries = [f"{base} {lang_q} {quals}".strip()]
    for fw in [t for t in stack if t.kind != "language"][:2]:
        queries.append(f"{base} {fw.search_term} {quals}")
    if len(kw) > 2:  # relaxed variant: GitHub ANDs every term, so drop the tail
        queries.append(f"{' '.join(kw[:2])} {lang_q} {quals}".strip())
    return list(dict.fromkeys(" ".join(q.split()) for q in queries))


def tech_match(repo: RepoInfo, tech: Tech) -> float:
    lang = (repo.language or "").lower()
    topics = {t.lower() for t in repo.topics}
    if tech.github_language and lang == tech.github_language.lower():
        return 1.0
    if topics & set(tech.topics):
        return 1.0
    haystack = f" {repo.full_name.lower().replace('/', ' ')} {repo.description.lower()} "
    for name in tech.names:
        if re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", haystack):
            return 0.7
    if tech.implies_languages and lang in {x.lower() for x in tech.implies_languages}:
        return 0.25  # right language, framework unconfirmed
    return 0.0


def stack_score(repo: RepoInfo, stack: list[Tech]) -> tuple[float, list[str]]:
    if not stack:
        return 1.0, []
    scores = [(tech, tech_match(repo, tech)) for tech in stack]
    total = sum(s for _, s in scores) / len(stack)
    return round(total, 3), [tech.label for tech, s in scores if s >= 0.7]


def feature_relevance(repo: RepoInfo, feature: str) -> float:
    kw = keywords(feature)
    if not kw:
        return 0.0
    text = f"{repo.full_name} {repo.description} {' '.join(repo.topics)}".lower()
    return sum(1 for k in kw if k in text) / len(kw)


def rank_repos(
    repos: list[RepoInfo], query: SearchQuery, stack: list[Tech], now: datetime | None = None
) -> list[RepoInfo]:
    now = now or datetime.now(UTC)
    for repo in repos:
        repo.stack_score, repo.matched_stack = stack_score(repo, stack)
        stars = min(1.0, math.log10(repo.stars + 1) / 5)
        if repo.updated_at:
            age_days = max(0.0, (now - repo.updated_at).total_seconds() / 86400)
            recency = max(0.0, 1 - max(0.0, age_days - 90) / (3 * 365))
        else:
            recency = 0.0
        relevance = feature_relevance(repo, query.feature)
        repo.rank_score = round(
            0.45 * repo.stack_score + 0.25 * relevance + 0.2 * stars + 0.1 * recency, 4
        )
    return sorted(repos, key=lambda r: (r.rank_score, r.stars), reverse=True)


def passes_filters(repo: RepoInfo, query: SearchQuery, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    if repo.stars < query.min_stars:
        return False
    if query.exclude_archived and repo.archived:
        return False
    cutoff = now - timedelta(days=query.updated_within_days or 0)
    return not (query.updated_within_days and repo.updated_at and repo.updated_at < cutoff)
