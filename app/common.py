"""Shared Streamlit helpers: cached services, session state, repo cards."""

from __future__ import annotations

from datetime import UTC, datetime

import streamlit as st

from appletforge.config import get_settings
from appletforge.models import RepoInfo
from appletforge.services import Services, build_services


@st.cache_resource(show_spinner="Starting services…")
def services() -> Services:
    """One set of clients per server process, shared across sessions."""
    return build_services(get_settings())


DEFAULTS: dict[str, object] = {
    "selected_repos": {},  # full_name -> RepoInfo, picked on Discover for Integrate
    "discovery": None,  # last DiscoveryResult
    "last_query": None,
    "fit_reports": {},  # full_name -> markdown
    "scout_reports": {},  # full_name -> dict
    "chat": [],  # [{role, content, result?}]
    "workspace_path": None,
    "resolved_branches": {},  # branch -> "merged" | "discarded"
}


def init_state() -> None:
    for key, value in DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = value.copy() if isinstance(value, dict | list) else value


def humanize_age(ts: datetime | None) -> str:
    if ts is None:
        return "unknown"
    days = (datetime.now(UTC) - ts).days
    if days < 1:
        return "today"
    if days < 31:
        return f"{days}d ago"
    if days < 365:
        return f"{days // 30}mo ago"
    return f"{days // 365}y ago"


def select_repo(repo: RepoInfo) -> None:
    st.session_state.selected_repos[repo.full_name] = repo
    st.toast(f"Added {repo.full_name} to the integration sources", icon="➕")


def repo_header(repo: RepoInfo) -> None:
    st.markdown(f"#### [{repo.full_name}]({repo.html_url})")
    if repo.description:
        st.write(repo.description)
    st.markdown(
        f"⭐ **{repo.stars:,}** · 🍴 {repo.forks:,} · 💻 {repo.language or 'n/a'} · "
        f"⚖️ {repo.license_spdx or 'no license'} · 🕒 pushed {humanize_age(repo.updated_at)}"
    )


def sidebar_status() -> None:
    svc = services()
    with st.sidebar:
        st.caption("Status")
        st.markdown(
            f"**LLM:** `{svc.llm.name}` · `{svc.llm.model}`  \n"
            f"**TinyFish:** {'🟢 on' if svc.tinyfish.enabled else '⚪ off'}  \n"
            f"**GitHub:** {'🔑 token' if svc.github.authenticated else '👤 anonymous'}"
        )
        if picked := st.session_state.get("selected_repos"):
            st.caption(f"{len(picked)} repo(s) picked for integration")
