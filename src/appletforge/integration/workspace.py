"""A user project the chatbot may edit, with every change made on a git branch.

GitOps-style safety: integrations never touch the user's current branch. Each
one lands as a reviewable commit on ``forge/<slug>-<timestamp>``; accepting
merges it, rejecting deletes the branch. All paths are confined to the
workspace root (no ``../`` escapes, no writes into ``.git``).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from appletforge.logging_setup import get_logger
from appletforge.models import ChangeAction, FileChange

log = get_logger("workspace")

IGNORED_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next",
    ".nuxt", "target", ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "coverage", ".turbo", ".gradle", "vendor",
}  # fmt: skip
CLONE_URL_RE = re.compile(r"^https://[\w.-]+/[\w.-]+/[\w.-]+?(\.git)?/?$")


class WorkspaceError(RuntimeError):
    pass


class Workspace:
    def __init__(
        self,
        root: Path,
        *,
        jail: Path | None = None,
        author_name: str = "Applet Forge Bot",
        author_email: str = "appletforge-bot@users.noreply.github.com",
    ) -> None:
        self.root = root.resolve()
        if jail is not None:
            jail = jail.resolve()
            if self.root != jail and jail not in self.root.parents:
                raise WorkspaceError(f"{self.root} is outside the workspace root {jail}")
        if not self.root.is_dir():
            raise WorkspaceError(f"{self.root} is not a directory")
        self.author_name = author_name
        self.author_email = author_email

    # -- construction helpers ------------------------------------------------------------------
    @classmethod
    def clone(cls, url: str, jail: Path, **kwargs: str) -> Workspace:
        url = url.strip()
        if not CLONE_URL_RE.match(url):
            raise WorkspaceError(
                "Only https:// git URLs like https://github.com/owner/repo are allowed"
            )
        name = url.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
        dest = (jail / name).resolve()
        if dest.exists():
            raise WorkspaceError(f"{dest.name} already exists in the workspace folder")
        jail.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            ["git", "clone", "--depth", "50", "--", url, str(dest)],
            capture_output=True, text=True, timeout=300, check=False,
        )  # fmt: skip
        if proc.returncode != 0:
            shutil.rmtree(dest, ignore_errors=True)
            raise WorkspaceError(f"git clone failed: {proc.stderr.strip()[:400]}")
        return cls(dest, jail=jail, **kwargs)

    @classmethod
    def create(cls, name: str, jail: Path, **kwargs: str) -> Workspace:
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")
        if not slug:
            raise WorkspaceError("invalid project name")
        dest = (jail / slug).resolve()
        dest.mkdir(parents=True, exist_ok=False)
        ws = cls(dest, jail=jail, **kwargs)
        (dest / "README.md").write_text(f"# {name}\n", encoding="utf-8")
        ws.ensure_git()
        return ws

    # -- git -------------------------------------------------------------------------
    def git(self, *args: str, check: bool = True) -> str:
        cmd = [
            "git", "-C", str(self.root),
            "-c", f"user.name={self.author_name}",
            "-c", f"user.email={self.author_email}",
            "-c", "commit.gpgsign=false",
            "-c", "core.autocrlf=false",
            *args,
        ]  # fmt: skip
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False,
                              encoding="utf-8", errors="replace")  # fmt: skip
        if check and proc.returncode != 0:
            raise WorkspaceError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:400]}")
        return proc.stdout

    @property
    def is_git_repo(self) -> bool:
        return (self.root / ".git").exists()

    def ensure_git(self) -> None:
        if self.is_git_repo:
            return
        self.git("init", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-m", "chore: initial snapshot before Applet Forge")
        log.info("initialised git repo", extra={"root": str(self.root)})

    def has_commits(self) -> bool:
        return self.is_git_repo and self.git("rev-parse", "--verify", "HEAD", check=False) != ""

    def current_branch(self) -> str:
        return self.git("rev-parse", "--abbrev-ref", "HEAD").strip()

    def is_clean(self) -> bool:
        return self.git("status", "--porcelain").strip() == ""

    def branches(self, prefix: str = "forge/") -> list[str]:
        out = self.git("branch", "--list", f"{prefix}*", "--format=%(refname:short)")
        return [b.strip() for b in out.splitlines() if b.strip()]

    def head_sha(self) -> str:
        return self.git("rev-parse", "HEAD").strip()

    def diff(self, base: str, head: str) -> str:
        return self.git("diff", "--no-color", f"{base}...{head}")

    def new_branch(self, slug: str) -> str:
        clean = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")[:40] or "feature"
        name = f"forge/{clean}-{datetime.now(UTC):%Y%m%d%H%M%S}"
        self.git("checkout", "-b", name)
        return name

    def commit_all(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-m", message)
        return self.head_sha()

    def accept(self, branch: str, into: str) -> None:
        self.git("checkout", into)
        self.git("merge", "--no-ff", "-m", f"Merge {branch} (Applet Forge integration)", branch)
        self.git("branch", "-d", branch)

    def reject(self, branch: str, back_to: str, *, clean_untracked: bool = False) -> None:
        if self.current_branch() == branch:
            self.git("reset", "--hard")
            if clean_untracked:  # only safe when the tree was clean before we wrote files
                self.git("clean", "-fd")
            self.git("checkout", back_to)
        self.git("branch", "-D", branch)

    # -- files -------------------------------------------------------------------------------
    def safe_path(self, rel: str) -> Path:
        rel = rel.replace("\\", "/").strip()
        pure = PurePosixPath(rel)
        if not rel or pure.is_absolute() or re.match(r"^[A-Za-z]:", rel):
            raise WorkspaceError(f"refusing absolute path: {rel!r}")
        if any(part in {"..", ".git"} for part in pure.parts):
            raise WorkspaceError(f"refusing unsafe path: {rel!r}")
        target = (self.root / Path(*pure.parts)).resolve()
        if target != self.root and self.root not in target.parents:
            raise WorkspaceError(f"path escapes the workspace: {rel!r}")
        return target

    def exists(self, rel: str) -> bool:
        try:
            return self.safe_path(rel).is_file()
        except WorkspaceError:
            return False

    def list_files(self, limit: int = 3000) -> list[str]:
        if self.is_git_repo:
            tracked = self.git("ls-files", "--cached", "--others", "--exclude-standard")
            files = [f for f in tracked.splitlines() if f.strip()]
        else:
            files = []
            for dirpath, dirnames, filenames in os.walk(self.root):
                dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
                rel_dir = Path(dirpath).relative_to(self.root)
                files += [(rel_dir / f).as_posix() for f in filenames]
        files = [f for f in files if not (set(PurePosixPath(f).parts) & IGNORED_DIRS)]
        return sorted(files)[:limit]

    def read(self, rel: str, max_bytes: int = 60_000) -> str:
        path = self.safe_path(rel)
        data = path.read_bytes()[:max_bytes]
        return data.decode("utf-8", errors="replace")

    def apply(self, change: FileChange) -> None:
        path = self.safe_path(change.path)
        if change.action == ChangeAction.DELETE:
            if path.is_file():
                path.unlink()
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        content = change.content if change.content.endswith("\n") else change.content + "\n"
        path.write_text(content, encoding="utf-8", newline="\n")
