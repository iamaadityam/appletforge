"""The integration pipeline: request -> GitHub source -> code written into the project.

A deterministic, code-orchestrated workflow (not an open-ended agent loop), so
each step is observable, testable and cheap to re-run:

1. analyze the user's project (tree, stack, manifests)
2. pick a source repo (the user's choice, or discovery search on the request)
3. LLM picks the source files that implement the feature; fetch them
4. optional TinyFish fetch of reference pages (docs, tutorials)
5. LLM picks the project files it needs to read
6. LLM writes the integration plan (complete file contents)
7. validate paths, check the license, then apply on a new git branch & commit
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import PurePosixPath

from pydantic import ValidationError

from appletforge.discovery.service import DiscoveryService
from appletforge.integration.context import ProjectContext, analyze_project
from appletforge.integration.licenses import license_warning
from appletforge.integration.prompts import (
    FILE_PICK_SCHEMA,
    PLAN_SCHEMA,
    PLAN_SYSTEM,
    SELECT_SOURCE_SYSTEM,
    SELECT_TARGET_SYSTEM,
    tag,
)
from appletforge.integration.workspace import Workspace, WorkspaceError
from appletforge.llm.base import ChatMessage, LLMProvider
from appletforge.logging_setup import get_logger
from appletforge.metrics import FILES_CHANGED, INTEGRATIONS
from appletforge.models import (
    ChangeAction,
    FileChange,
    IntegrationPlan,
    IntegrationResult,
    RepoInfo,
    SearchQuery,
)
from appletforge.sources.github import GitHubClient
from appletforge.sources.http import SourceError
from appletforge.sources.tinyfish import TinyFishClient

log = get_logger("engine")

Progress = Callable[[str], None]

SKIP_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".bmp", ".pdf", ".zip", ".gz",
    ".tar", ".tgz", ".woff", ".woff2", ".ttf", ".eot", ".otf", ".mp4", ".mp3", ".wav", ".lock",
    ".map", ".exe", ".dll", ".so", ".dylib", ".pyc", ".jar", ".class", ".db", ".sqlite",
    ".bin", ".pkl", ".pt", ".onnx", ".min.js", ".min.css",
}  # fmt: skip
LOCKFILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "go.sum",
    "composer.lock", "Gemfile.lock", "uv.lock", "bun.lockb", "Pipfile.lock",
}  # fmt: skip
SKIP_DIRS = {"node_modules", "dist", "build", "vendor", ".git", "__pycache__", ".next", "coverage"}
MAX_CHANGES = 25
SELECTION_TOKENS = 16_000


class IntegrationError(RuntimeError):
    pass


def _usable_source(path: str, size: int, max_bytes: int) -> bool:
    p = PurePosixPath(path)
    if p.name in LOCKFILES or size > max_bytes or set(p.parts) & SKIP_DIRS:
        return False
    return not any(path.lower().endswith(ext) for ext in SKIP_EXT)


def _is_protected(path: str) -> bool:
    name = PurePosixPath(path).name
    if name in LOCKFILES or name == ".env":
        return True
    return name.startswith(".env.") and name != ".env.example"


def unified_diff(ws: Workspace, changes: list[FileChange]) -> str:
    chunks: list[str] = []
    for c in changes:
        old = ws.read(c.path, max_bytes=2_000_000) if ws.exists(c.path) else ""
        new = "" if c.action == ChangeAction.DELETE else c.content
        if new and not new.endswith("\n"):
            new += "\n"
        chunks.extend(
            difflib.unified_diff(
                old.splitlines(keepends=True),
                new.splitlines(keepends=True),
                fromfile=f"a/{c.path}" if old else "/dev/null",
                tofile=f"b/{c.path}" if new else "/dev/null",
            )
        )
    return "".join(chunks)


class IntegrationEngine:
    def __init__(
        self,
        llm: LLMProvider,
        github: GitHubClient,
        tinyfish: TinyFishClient,
        discovery: DiscoveryService,
        *,
        max_source_files: int = 12,
        max_source_file_bytes: int = 60_000,
        max_target_files: int = 15,
    ) -> None:
        self.llm = llm
        self.github = github
        self.tinyfish = tinyfish
        self.discovery = discovery
        self.max_source_files = max_source_files
        self.max_source_file_bytes = max_source_file_bytes
        self.max_target_files = max_target_files

    # -- step 2 ------------------------------------------------------------------------------
    def find_source_repo(self, request: str, ctx: ProjectContext) -> RepoInfo:
        result = self.discovery.search(
            SearchQuery(
                feature=request,
                stack=ctx.stack[:4],
                min_stars=10,
                max_results=5,
                use_tinyfish=self.tinyfish.enabled,
            )
        )
        if not result.repos:
            raise IntegrationError(
                "No GitHub repository implementing this was found for your stack. "
                "Pick one on the Discover page or paste a repo URL in the sidebar."
            )
        return result.repos[0]

    # -- step 3 ------------------------------------------------------------------------------
    def _pick(self, system: str, prompt: str, allowed: set[str], limit: int) -> list[str]:
        data = self.llm.complete_json(
            system.format(limit=limit),
            [{"role": "user", "content": prompt}],
            FILE_PICK_SCHEMA,
            max_tokens=SELECTION_TOKENS,
        )
        picked = [p for p in data.get("files", []) if isinstance(p, str)]
        return [p for p in dict.fromkeys(picked) if p in allowed][:limit]

    def gather_source(
        self, repo: RepoInfo, request: str, progress: Progress
    ) -> tuple[dict[str, str], str]:
        progress(f"Reading the file tree of **{repo.full_name}**")
        tree = self.github.get_tree(repo.full_name, repo.default_branch)
        usable = [
            e for e in tree if _usable_source(e["path"], e["size"], self.max_source_file_bytes)
        ]
        if not usable:
            raise IntegrationError(f"{repo.full_name} has no readable source files.")
        readme = ""
        if self.tinyfish.enabled:
            try:
                pages = self.tinyfish.fetch([repo.html_url], purpose="read the project README")
                readme = pages[0].text if pages else ""
            except SourceError as exc:
                log.info("tinyfish readme fetch failed", extra={"err": str(exc)})
        readme = readme or self.github.get_readme(repo.full_name)

        progress("Locating the files that implement the feature")
        listing = "\n".join(f"{e['path']} ({e['size']} B)" for e in usable[:2500])
        prompt = "\n\n".join(
            [
                tag("feature_request", request),
                tag("repository", f"{repo.full_name}: {repo.description}"),
                tag("readme", readme[:15_000]),
                tag("files", listing),
            ]
        )
        allowed = {e["path"] for e in usable}
        paths = self._pick(SELECT_SOURCE_SYSTEM, prompt, allowed, self.max_source_files)
        if not paths:
            raise IntegrationError(f"Could not find code for this feature in {repo.full_name}.")

        progress(f"Downloading {len(paths)} source files")

        def load(path: str) -> tuple[str, str | None]:
            try:
                return path, self.github.get_file(repo.full_name, repo.default_branch, path)
            except Exception as exc:
                log.warning("source file fetch failed", extra={"path": path, "err": str(exc)})
                return path, None

        with ThreadPoolExecutor(max_workers=6) as pool:
            files = {p: c for p, c in pool.map(load, paths) if c is not None}
        if not files:
            raise IntegrationError("Downloading the source files failed.")
        return files, readme

    # -- step 4 ------------------------------------------------------------------------------
    def gather_references(self, urls: list[str], request: str, progress: Progress) -> str:
        if not urls:
            return ""
        if not self.tinyfish.enabled:
            progress("Skipping reference URLs: TinyFish is not configured")
            return ""
        progress(f"Scraping {len(urls)} reference page(s) with TinyFish")
        try:
            pages = self.tinyfish.fetch(urls[:5], purpose=f"documentation for: {request}")
        except SourceError as exc:
            progress(f"Reference scraping failed: {exc}")
            return ""
        return "\n\n".join(tag("page", p.text[:20_000], url=p.final_url) for p in pages)

    # -- step 5 ------------------------------------------------------------------------------
    def gather_target(
        self, ws: Workspace, ctx: ProjectContext, request: str, progress: Progress
    ) -> dict[str, str]:
        progress("Choosing which of your files to update")
        must = list(ctx.manifests)
        picked: list[str] = []
        if not ctx.is_empty:
            prompt = "\n\n".join(
                [
                    tag("feature_request", request),
                    tag("detected_stack", ", ".join(ctx.stack) or "unknown"),
                    tag("files", ctx.tree_text()),
                ]
            )
            picked = self._pick(SELECT_TARGET_SYSTEM, prompt, set(ctx.files), self.max_target_files)
        files: dict[str, str] = {}
        for path in dict.fromkeys([*must, *picked]):
            try:
                files[path] = ws.read(path)
            except (OSError, WorkspaceError):
                continue
        return files

    # -- step 6 ------------------------------------------------------------------------------
    def write_plan(
        self,
        request: str,
        repo: RepoInfo,
        ctx: ProjectContext,
        source_files: dict[str, str],
        target_files: dict[str, str],
        references: str,
        history: list[ChatMessage],
        progress: Progress,
    ) -> IntegrationPlan:
        progress("Writing the integration (this is the long step)")
        license_name = repo.license_spdx or "no license"
        system = PLAN_SYSTEM.replace("{repo}", repo.full_name).replace("{license}", license_name)
        sections = [
            tag(
                "source_repository",
                f"{repo.full_name} ({repo.html_url})\nlicense: {license_name}\n"
                f"description: {repo.description}",
            ),
            *(tag("source_file", body, path=p) for p, body in source_files.items()),
            tag("project_stack", ", ".join(ctx.stack) or "unknown / empty project"),
            tag("project_tree", ctx.tree_text()),
            *(tag("project_file", body, path=p) for p, body in target_files.items()),
        ]
        if references:
            sections.append(tag("reference_pages", references))
        sections.append(tag("feature_request", request))
        messages: list[ChatMessage] = [
            *history[-6:],
            {"role": "user", "content": "\n\n".join(sections)},
        ]
        data = self.llm.complete_json(system, messages, PLAN_SCHEMA)
        try:
            return IntegrationPlan.model_validate(data)
        except ValidationError as exc:
            raise IntegrationError(f"The model returned an invalid plan: {exc}") from exc

    # -- step 7 ------------------------------------------------------------------------------
    @staticmethod
    def validate_plan(plan: IntegrationPlan, ws: Workspace) -> tuple[list[FileChange], list[str]]:
        warnings: list[str] = []
        by_path: dict[str, FileChange] = {}
        for change in plan.changes:
            path = change.path.replace("\\", "/").strip().removeprefix("./")
            try:
                ws.safe_path(path)
            except WorkspaceError as exc:
                warnings.append(f"Skipped {path!r}: {exc}")
                continue
            if _is_protected(path):
                warnings.append(f"Skipped protected file {path}")
                continue
            exists = ws.exists(path)
            action = change.action
            if action == ChangeAction.DELETE and not exists:
                continue
            if action == ChangeAction.MODIFY and not exists:
                action = ChangeAction.CREATE
            elif action == ChangeAction.CREATE and exists:
                action = ChangeAction.MODIFY
            if action != ChangeAction.DELETE and not change.content.strip():
                warnings.append(f"Skipped {path}: the model returned empty content")
                continue
            by_path[path] = change.model_copy(update={"path": path, "action": action})
        changes = list(by_path.values())
        if len(changes) > MAX_CHANGES:
            warnings.append(f"Plan touched {len(changes)} files; kept the first {MAX_CHANGES}.")
            changes = changes[:MAX_CHANGES]
        return changes, warnings

    @staticmethod
    def _notice(ws: Workspace, repo: RepoInfo, request: str) -> FileChange:
        path = "THIRD_PARTY_NOTICES.md"
        current = (
            ws.read(path)
            if ws.exists(path)
            else ("# Third-party notices\n\nCode integrated by Applet Forge from these projects:\n")
        )
        line = (
            f"- [{repo.full_name}]({repo.html_url}), "
            f"license: {repo.license_spdx or 'none declared'}"
            f", {datetime.now(UTC):%Y-%m-%d}: {request.strip().splitlines()[0][:120]}\n"
        )
        action = ChangeAction.MODIFY if ws.exists(path) else ChangeAction.CREATE
        return FileChange(path=path, action=action, content=current.rstrip("\n") + "\n" + line)

    # -- orchestration ---------------------------------------------------------------------
    def run(
        self,
        request: str,
        ws: Workspace,
        *,
        source_repo: RepoInfo | None = None,
        reference_urls: list[str] | None = None,
        history: list[ChatMessage] | None = None,
        dry_run: bool = False,
        progress: Progress = lambda _msg: None,
    ) -> IntegrationResult:
        try:
            result = self._run(
                request, ws, source_repo, reference_urls or [], history or [], dry_run, progress
            )
        except Exception:
            INTEGRATIONS.labels("failed").inc()
            raise
        INTEGRATIONS.labels("dry_run" if dry_run else "applied").inc()
        return result

    def _run(
        self,
        request: str,
        ws: Workspace,
        repo: RepoInfo | None,
        reference_urls: list[str],
        history: list[ChatMessage],
        dry_run: bool,
        progress: Progress,
    ) -> IntegrationResult:
        if not dry_run:
            ws.ensure_git()
            if not ws.is_clean():
                raise IntegrationError(
                    "Your project has uncommitted changes. Commit or stash them first so the "
                    "integration can be reviewed (and rolled back) as one clean commit."
                )

        progress("Analyzing your project")
        ctx = analyze_project(ws)

        if repo is None:
            progress("Searching GitHub for an implementation to reuse")
            repo = self.find_source_repo(request, ctx)
        progress(f"Source: [{repo.full_name}]({repo.html_url}) ⭐ {repo.stars}")

        warnings: list[str] = []
        if warn := license_warning(repo.license_spdx):
            warnings.append(warn)

        source_files, _readme = self.gather_source(repo, request, progress)
        references = self.gather_references(reference_urls, request, progress)
        target_files = self.gather_target(ws, ctx, request, progress)
        plan = self.write_plan(
            request, repo, ctx, source_files, target_files, references, history, progress
        )

        changes, plan_warnings = self.validate_plan(plan, ws)
        warnings += plan_warnings
        if not changes:
            raise IntegrationError("The model produced no applicable file changes.")
        plan.changes = changes

        result = IntegrationResult(
            plan=plan,
            source_repo=repo.full_name,
            source_license=repo.license_spdx,
            dry_run=dry_run,
            warnings=warnings,
        )
        if dry_run:
            result.diff = unified_diff(ws, changes)
            return result

        progress("Applying changes on a new git branch")
        base = ws.current_branch()
        branch = ws.new_branch(request.split("\n", 1)[0])
        try:
            for change in [*changes, self._notice(ws, repo, request)]:
                ws.apply(change)
            title = plan.summary.strip().splitlines()[0].lstrip("#* ").strip()[:68] or request[:68]
            sha = ws.commit_all(
                f"feat: {title}\n\n{plan.summary.strip()}\n\n"
                f"Integrated by Applet Forge from {repo.html_url} "
                f"(license: {repo.license_spdx or 'none declared'}).\n"
                f"Source files: {', '.join(plan.source_files_used or list(source_files))}\n"
                f"Request: {request.strip()[:500]}"
            )
        except Exception:
            # leave the project exactly as we found it (it was clean before we started)
            ws.reject(branch, base, clean_untracked=True)
            raise
        FILES_CHANGED.inc(len(changes))
        result.branch, result.base_branch, result.commit_sha = branch, base, sha
        result.diff = ws.diff(base, branch)
        result.applied = True
        log.info("integration applied", extra={"branch": branch, "files": len(changes)})
        return result
