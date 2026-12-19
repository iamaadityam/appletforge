import pytest

from appletforge.discovery.service import DiscoveryService
from appletforge.integration.engine import IntegrationEngine, IntegrationError
from appletforge.integration.workspace import Workspace
from appletforge.models import RepoInfo
from appletforge.sources.github import GitHubClient
from appletforge.sources.tinyfish import TinyFishClient

from .conftest import FakeLLM, mock_transport

SOURCE = RepoInfo(
    full_name="auth/fastapi-jwt",
    html_url="https://github.com/auth/fastapi-jwt",
    description="JWT auth for FastAPI",
    stars=900,
    language="Python",
    license_spdx="MIT",
    default_branch="main",
)

ROUTES = {
    "api.github.com/repos/auth/fastapi-jwt/git/trees/main": {
        "tree": [
            {"path": "app/auth.py", "type": "blob", "size": 500},
            {"path": "app/security.py", "type": "blob", "size": 300},
            {"path": "README.md", "type": "blob", "size": 100},
            {"path": "poetry.lock", "type": "blob", "size": 100},
            {"path": "static/logo.png", "type": "blob", "size": 100},
        ]
    },
    "api.github.com/repos/auth/fastapi-jwt/readme": "# fastapi-jwt",
    "raw.githubusercontent.com/auth/fastapi-jwt/main/app/auth.py": "def login(): ...",
    "raw.githubusercontent.com/auth/fastapi-jwt/main/app/security.py": "SECRET = 'x'",
}

PLAN = {
    "summary": "Added **JWT login** adapted from auth/fastapi-jwt.",
    "changes": [
        {"path": "auth.py", "action": "create", "content": "# Adapted from auth/fastapi-jwt (MIT)\ndef login(): ...", "reason": "login route"},
        {"path": "main.py", "action": "modify", "content": "from fastapi import FastAPI\nfrom auth import login\napp = FastAPI()\n", "reason": "wire router"},
        {"path": "requirements.txt", "action": "modify", "content": "fastapi==0.115.0\nuvicorn\npyjwt\n", "reason": "dependency"},
        {"path": "routes/users.py", "action": "modify", "content": "users = []", "reason": "new module"},
        {"path": "../evil.py", "action": "create", "content": "boom", "reason": "escape"},
        {"path": ".env", "action": "create", "content": "SECRET=1", "reason": "secret"},
        {"path": "empty.py", "action": "create", "content": "  ", "reason": "nothing"},
    ],
    "dependencies": [{"ecosystem": "pip", "name": "pyjwt", "version": ""}],
    "post_steps": ["pip install -r requirements.txt"],
    "source_files_used": ["app/auth.py", "app/security.py"],
}  # fmt: skip


def make_engine(llm: FakeLLM, routes=None) -> IntegrationEngine:
    transport = mock_transport(routes or ROUTES)
    gh = GitHubClient(transport=transport)
    tf = TinyFishClient(None)
    return IntegrationEngine(llm, gh, tf, DiscoveryService(gh, tf, llm))


def scripted_llm() -> FakeLLM:
    return FakeLLM(
        [
            {"files": ["app/auth.py", "app/security.py", "not/real.py"], "rationale": "core"},
            {"files": ["main.py", "nope.py"], "rationale": "entry point"},
            PLAN,
        ]
    )


def test_run_applies_on_branch_with_attribution(project: Workspace):
    llm = scripted_llm()
    steps: list[str] = []
    result = make_engine(llm).run(
        "Add JWT login", project, source_repo=SOURCE, progress=steps.append
    )

    assert result.applied and not result.dry_run
    assert result.base_branch == "main"
    assert result.branch and result.branch.startswith("forge/add-jwt-login-")
    assert project.current_branch() == result.branch
    root = project.root
    assert (root / "auth.py").read_text().startswith("# Adapted from auth/fastapi-jwt (MIT)")
    assert "pyjwt" in (root / "requirements.txt").read_text()
    assert (root / "routes" / "users.py").exists()  # modify of a missing file became create
    assert not (root.parent / "evil.py").exists()
    assert not (root / ".env").exists()
    notices = (root / "THIRD_PARTY_NOTICES.md").read_text()
    assert "auth/fastapi-jwt" in notices and "MIT" in notices

    actions = {c.path: c.action.value for c in result.plan.changes}
    assert actions == {
        "auth.py": "create",
        "main.py": "modify",
        "requirements.txt": "modify",
        "routes/users.py": "create",
    }
    assert any("../evil.py" in w for w in result.warnings)
    assert any(".env" in w for w in result.warnings)
    assert "+pyjwt" in result.diff

    message = project.git("log", "-1", "--format=%B")
    assert "https://github.com/auth/fastapi-jwt" in message and "license: MIT" in message
    assert project.is_clean()
    assert steps[0] == "Analyzing your project"

    # source file selection only offered usable files
    source_prompt = llm.calls[0]["messages"][0]["content"]
    assert "app/auth.py" in source_prompt
    assert "poetry.lock" not in source_prompt and "logo.png" not in source_prompt
    # plan prompt carried the downloaded source and the target file
    plan_prompt = llm.calls[2]["messages"][-1]["content"]
    assert "def login(): ..." in plan_prompt and 'path="main.py"' in plan_prompt


def test_dry_run_writes_nothing(project: Workspace):
    before = (project.root / "main.py").read_text()
    result = make_engine(scripted_llm()).run(
        "Add JWT login", project, source_repo=SOURCE, dry_run=True
    )
    assert result.dry_run and not result.applied and result.branch is None
    assert "+++ b/auth.py" in result.diff
    assert (project.root / "main.py").read_text() == before
    assert not (project.root / "auth.py").exists()
    assert project.branches() == []


def test_dirty_tree_is_refused(project: Workspace):
    (project.root / "main.py").write_text("changed")
    with pytest.raises(IntegrationError, match="uncommitted"):
        make_engine(scripted_llm()).run("x", project, source_repo=SOURCE)


def test_license_warning_for_unlicensed_source(project: Workspace):
    unlicensed = SOURCE.model_copy(update={"license_spdx": None})
    result = make_engine(scripted_llm()).run(
        "Add JWT login", project, source_repo=unlicensed, dry_run=True
    )
    assert any("no license" in w for w in result.warnings)


def test_auto_search_picks_top_repo(project: Workspace):
    routes = {
        **ROUTES,
        "api.github.com/search/repositories": {
            "items": [
                {
                    "full_name": "auth/fastapi-jwt",
                    "html_url": "https://github.com/auth/fastapi-jwt",
                    "description": "jwt login for fastapi",
                    "stargazers_count": 900,
                    "language": "Python",
                    "topics": ["fastapi", "jwt"],
                    "license": {"spdx_id": "MIT"},
                    "pushed_at": "2026-12-01T00:00:00Z",
                    "default_branch": "main",
                }
            ]
        },
    }
    result = make_engine(scripted_llm(), routes).run("Add JWT login", project, dry_run=True)
    assert result.source_repo == "auth/fastapi-jwt"


def test_no_source_found_is_a_clear_error(project: Workspace):
    routes = {"api.github.com/search/repositories": {"items": []}}
    with pytest.raises(IntegrationError, match="Discover"):
        make_engine(FakeLLM(), routes).run("Add quantum teleport", project, dry_run=True)


def test_failed_apply_rolls_back(project: Workspace, monkeypatch):
    original = Workspace.apply

    def flaky(self, change):
        if change.path == "requirements.txt":
            raise OSError("disk full")
        return original(self, change)

    monkeypatch.setattr(Workspace, "apply", flaky)
    with pytest.raises(OSError):
        make_engine(scripted_llm()).run("Add JWT login", project, source_repo=SOURCE)
    assert project.current_branch() == "main"
    assert project.branches() == []
    assert not (project.root / "auth.py").exists()
    assert project.is_clean()
