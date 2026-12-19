"""Understand the target project before changing it."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from appletforge.integration.workspace import Workspace

MANIFESTS = (
    "package.json", "requirements.txt", "pyproject.toml", "Pipfile", "setup.py", "go.mod",
    "Cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json", "Gemfile",
    "pubspec.yaml", "Dockerfile", "docker-compose.yml", "compose.yaml",
)  # fmt: skip

_NPM_HINTS = {
    "react": "React", "next": "Next.js", "vue": "Vue", "nuxt": "Nuxt", "svelte": "Svelte",
    "@angular/core": "Angular", "express": "Express", "@nestjs/core": "NestJS",
    "tailwindcss": "Tailwind CSS", "mongoose": "MongoDB", "pg": "PostgreSQL",
    "prisma": "Prisma", "typescript": "TypeScript", "react-native": "React Native",
}  # fmt: skip
_PY_HINTS = {
    "fastapi": "FastAPI", "django": "Django", "flask": "Flask", "streamlit": "Streamlit",
    "gradio": "Gradio", "sqlalchemy": "SQLAlchemy", "psycopg": "PostgreSQL",
    "psycopg2": "PostgreSQL", "pymongo": "MongoDB", "redis": "Redis", "langchain": "LangChain",
    "torch": "PyTorch", "anthropic": "Claude API",
}  # fmt: skip
_EXT_LANG = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin",
    ".cs": "C#", ".php": "PHP", ".rb": "Ruby", ".dart": "Dart", ".swift": "Swift",
}  # fmt: skip


@dataclass
class ProjectContext:
    files: list[str]
    stack: list[str] = field(default_factory=list)
    manifests: dict[str, str] = field(default_factory=dict)
    readme: str = ""

    @property
    def is_empty(self) -> bool:
        return len([f for f in self.files if f.lower() != "readme.md"]) == 0

    def tree_text(self, limit: int = 800) -> str:
        shown = self.files[:limit]
        extra = len(self.files) - len(shown)
        return "\n".join(shown) + (f"\n... and {extra} more files" if extra > 0 else "")


def detect_stack(files: list[str], manifests: dict[str, str]) -> list[str]:
    stack: list[str] = []

    def add(item: str) -> None:
        if item not in stack:
            stack.append(item)

    counts: dict[str, int] = {}
    for f in files:
        lang = _EXT_LANG.get(PurePosixPath(f).suffix.lower())
        if lang:
            counts[lang] = counts.get(lang, 0) + 1
    for lang, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:3]:
        add(lang)

    if pkg := manifests.get("package.json"):
        try:
            data = json.loads(pkg)
            deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
        except (ValueError, AttributeError):
            deps = {}
        for dep, label in _NPM_HINTS.items():
            if dep in deps:
                add(label)
    py_text = " ".join(
        manifests.get(n, "") for n in ("requirements.txt", "pyproject.toml", "Pipfile", "setup.py")
    ).lower()
    for dep, label in _PY_HINTS.items():
        if re.search(rf"(?<![a-z0-9_-]){re.escape(dep)}(?![a-z0-9_])", py_text):
            add(label)
    if any(n in manifests for n in ("Dockerfile", "docker-compose.yml", "compose.yaml")):
        add("Docker")
    return stack


def analyze_project(ws: Workspace) -> ProjectContext:
    files = ws.list_files()
    manifests = {}
    for name in MANIFESTS:
        if name in files:
            manifests[name] = ws.read(name, max_bytes=20_000)
    readme = next((f for f in files if f.lower() == "readme.md"), None)
    return ProjectContext(
        files=files,
        stack=detect_stack(files, manifests),
        manifests=manifests,
        readme=ws.read(readme, max_bytes=8_000) if readme else "",
    )
