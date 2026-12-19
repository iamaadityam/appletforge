from pathlib import Path

import pytest

from appletforge.integration.context import analyze_project
from appletforge.integration.workspace import Workspace, WorkspaceError
from appletforge.models import ChangeAction, FileChange


def test_workspace_must_be_inside_jail(tmp_path: Path, jail: Path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    with pytest.raises(WorkspaceError, match="outside"):
        Workspace(outside, jail=jail)


@pytest.mark.parametrize(
    "bad",
    ["../escape.py", "a/../../escape.py", "/etc/passwd", "C:/Windows/x", ".git/config", ""],
)
def test_safe_path_rejects_escapes(project: Workspace, bad: str):
    with pytest.raises(WorkspaceError):
        project.safe_path(bad)


def test_safe_path_accepts_nested(project: Workspace):
    assert project.safe_path("app/routes/auth.py") == project.root / "app" / "routes" / "auth.py"
    assert project.safe_path("app\\models.py") == project.root / "app" / "models.py"


def test_create_initialises_git(jail: Path):
    ws = Workspace.create("My New App!", jail)
    assert ws.root.name == "My-New-App"
    assert ws.is_git_repo and ws.has_commits() and ws.is_clean()


def test_clone_rejects_non_https(jail: Path):
    with pytest.raises(WorkspaceError, match="https"):
        Workspace.clone("git@github.com:a/b.git", jail)
    with pytest.raises(WorkspaceError, match="https"):
        Workspace.clone("file:///etc", jail)


def test_branch_commit_accept_flow(project: Workspace):
    assert project.current_branch() == "main"
    branch = project.new_branch("Add JWT auth!")
    assert branch.startswith("forge/add-jwt-auth-")
    project.apply(FileChange(path="auth.py", action=ChangeAction.CREATE, content="x = 1"))
    sha = project.commit_all("feat: auth")
    assert len(sha) == 40
    assert "+x = 1" in project.diff("main", branch)
    project.accept(branch, "main")
    assert project.current_branch() == "main"
    assert (project.root / "auth.py").read_text() == "x = 1\n"
    assert project.branches() == []


def test_reject_restores_base(project: Workspace):
    branch = project.new_branch("experiment")
    project.apply(FileChange(path="main.py", action=ChangeAction.DELETE))
    project.commit_all("remove main")
    project.reject(branch, "main")
    assert project.current_branch() == "main"
    assert (project.root / "main.py").exists()
    assert branch not in project.branches()


def test_analyze_project_detects_stack(project: Workspace):
    (project.root / "package.json").write_text(
        '{"dependencies": {"react": "^18"}, "devDependencies": {"typescript": "^5"}}'
    )
    ctx = analyze_project(project)
    assert "main.py" in ctx.files
    assert ctx.stack[:1] == ["Python"]
    assert {"FastAPI", "React", "TypeScript"} <= set(ctx.stack)
    assert "requirements.txt" in ctx.manifests
