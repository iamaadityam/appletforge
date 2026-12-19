"""Domain models shared by the discovery and integration layers."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class RepoSource(StrEnum):
    GITHUB_API = "github_api"
    TINYFISH_SEARCH = "tinyfish_search"


class RepoInfo(BaseModel):
    full_name: str
    html_url: str
    description: str = ""
    stars: int = 0
    forks: int = 0
    language: str | None = None
    topics: list[str] = Field(default_factory=list)
    license_spdx: str | None = None
    updated_at: datetime | None = None
    default_branch: str = "main"
    archived: bool = False
    sources: list[RepoSource] = Field(default_factory=list)
    # filled by the ranking step
    stack_score: float = 0.0
    matched_stack: list[str] = Field(default_factory=list)
    rank_score: float = 0.0

    @property
    def owner(self) -> str:
        return self.full_name.split("/", 1)[0]

    @property
    def name(self) -> str:
        return self.full_name.split("/", 1)[1]


class SearchQuery(BaseModel):
    feature: str = Field(min_length=2, description="What the applet should do")
    stack: list[str] = Field(default_factory=list, description="Required technologies")
    min_stars: int = 5
    max_results: int = 20
    updated_within_days: int | None = 730
    use_tinyfish: bool = True
    exclude_archived: bool = True


class ChangeAction(StrEnum):
    CREATE = "create"
    MODIFY = "modify"
    DELETE = "delete"


class FileChange(BaseModel):
    path: str = Field(description="Path relative to the project root, forward slashes")
    action: ChangeAction
    content: str = Field(default="", description="Full new file content (empty for delete)")
    reason: str = ""


class Dependency(BaseModel):
    ecosystem: str = Field(description="pip | npm | go | cargo | maven | other")
    name: str
    version: str = ""


class IntegrationPlan(BaseModel):
    summary: str
    changes: list[FileChange] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    post_steps: list[str] = Field(default_factory=list)
    source_files_used: list[str] = Field(default_factory=list)


class IntegrationResult(BaseModel):
    plan: IntegrationPlan
    source_repo: str | None = None
    source_license: str | None = None
    branch: str | None = None
    base_branch: str | None = None
    commit_sha: str | None = None
    diff: str = ""
    applied: bool = False
    dry_run: bool = False
    warnings: list[str] = Field(default_factory=list)
