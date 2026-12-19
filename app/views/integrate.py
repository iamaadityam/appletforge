from pathlib import Path

import streamlit as st

from appletforge.integration import IntegrationError, Workspace, WorkspaceError
from appletforge.integration.context import analyze_project
from appletforge.llm import ChatMessage, LLMError
from appletforge.models import IntegrationResult, RepoInfo
from appletforge.sources import SourceError, parse_repo_url
from common import init_state, services, sidebar_status

init_state()
svc = services()
settings = svc.settings
sidebar_status()
jail = settings.workspace_root.resolve()
ws_kwargs = {"author_name": settings.git_author_name, "author_email": settings.git_author_email}

st.title("🤖 Integrate")
st.caption(
    "Describe a feature. The bot finds a GitHub implementation, adapts it to your project "
    "and commits it on a `forge/*` branch for you to merge or discard."
)


# --- sidebar: workspace -----------------------------------------------------------------
def open_workspace(path: Path) -> Workspace:
    return Workspace(path, jail=jail, **ws_kwargs)


with st.sidebar:
    st.header("📁 Project")
    st.caption(f"Workspace root: `{jail}`")
    mode = st.radio("Source", ["Open existing", "Clone git URL", "New project"], horizontal=False)
    if mode == "Open existing":
        projects = sorted(
            p.name for p in jail.iterdir() if p.is_dir() and not p.name.startswith(".")
        )
        if projects:
            current = Path(st.session_state.workspace_path or "").name
            choice = st.selectbox(
                "Project", projects, index=projects.index(current) if current in projects else 0
            )
            st.session_state.workspace_path = str(jail / choice)
        else:
            st.info("No projects yet: clone one or create a new one.")
    elif mode == "Clone git URL":
        url = st.text_input("HTTPS git URL", placeholder="https://github.com/you/your-app")
        if st.button("Clone", width="stretch"):
            with st.spinner("Cloning…"):
                try:
                    ws = Workspace.clone(url, jail, **ws_kwargs)
                    st.session_state.workspace_path = str(ws.root)
                    st.success(f"Cloned into {ws.root.name}")
                except WorkspaceError as exc:
                    st.error(str(exc))
    else:
        name = st.text_input("Project name", placeholder="my-new-app")
        if st.button("Create", width="stretch"):
            try:
                ws = Workspace.create(name, jail, **ws_kwargs)
                st.session_state.workspace_path = str(ws.root)
                st.success(f"Created {ws.root.name}")
            except (WorkspaceError, OSError) as exc:
                st.error(str(exc))

workspace: Workspace | None = None
if st.session_state.workspace_path:
    try:
        workspace = open_workspace(Path(st.session_state.workspace_path))
    except WorkspaceError as exc:
        st.sidebar.error(str(exc))

with st.sidebar:
    if workspace:
        ctx = analyze_project(workspace)
        branch = workspace.current_branch() if workspace.has_commits() else "(no commits)"
        clean = workspace.is_clean() if workspace.is_git_repo else True
        st.markdown(
            f"**{workspace.root.name}** · `{branch}` · {'clean' if clean else '⚠️ uncommitted changes'}"
            f"  \n{len(ctx.files)} files · stack: {', '.join(ctx.stack) or 'unknown'}"
        )

    st.header("🧬 GitHub source")
    picked: dict[str, RepoInfo] = st.session_state.selected_repos
    options = ["🔍 Auto-search GitHub", *picked]
    source_choice = st.radio("Integrate from", options, index=1 if picked else 0)
    manual_url = st.text_input("…or paste a repo URL", placeholder="https://github.com/owner/repo")
    if picked and st.button("Clear picked repos", width="stretch"):
        st.session_state.selected_repos = {}
        st.rerun()

    st.header("🐟 Reference pages")
    ref_text = st.text_area(
        "Docs / tutorial URLs (one per line)",
        height=80,
        help="Scraped with TinyFish Fetch and given to the model as extra context",
        disabled=not svc.tinyfish.enabled,
    )
    dry_run = st.toggle("Dry run (preview diff, write nothing)", value=False)
    if st.button("🧹 New conversation", width="stretch"):
        st.session_state.chat = []
        st.rerun()


# --- result rendering ---------------------------------------------------------------------
def render_result(result: IntegrationResult, idx: int) -> None:
    plan = result.plan
    st.markdown(plan.summary)
    if result.source_repo:
        st.caption(
            f"Source: [{result.source_repo}](https://github.com/{result.source_repo}) · "
            f"license `{result.source_license or 'none declared'}`"
        )
    for warn in result.warnings:
        st.warning(warn)
    st.dataframe(
        [{"file": c.path, "action": c.action.value, "why": c.reason} for c in plan.changes],
        hide_index=True,
        width="stretch",
    )
    if plan.dependencies:
        st.markdown(
            "**Dependencies added:** "
            + ", ".join(
                f"`{d.name}{d.version and ' ' + d.version}` ({d.ecosystem})"
                for d in plan.dependencies
            )
        )
    if plan.post_steps:
        st.markdown("**Next steps**\n" + "\n".join(f"1. {s}" for s in plan.post_steps))
    with st.expander("Diff", expanded=False):
        st.code(result.diff or "(empty)", language="diff")

    if result.dry_run:
        st.info("Dry run: nothing was written. Turn dry run off and send again to apply.")
        return
    status = st.session_state.resolved_branches.get(result.branch)
    if status:
        st.success(f"Branch `{result.branch}` {status}.")
        return
    st.markdown(f"Committed `{(result.commit_sha or '')[:8]}` on branch **`{result.branch}`**")
    c1, c2 = st.columns(2)
    if c1.button(
        "✅ Merge into " + (result.base_branch or "base"), key=f"merge-{idx}", type="primary"
    ):
        try:
            assert workspace is not None
            workspace.accept(result.branch or "", result.base_branch or "main")
            st.session_state.resolved_branches[result.branch] = f"merged into {result.base_branch}"
            st.rerun()
        except (WorkspaceError, AssertionError) as exc:
            st.error(f"Merge failed: {exc}")
    if c2.button("🗑️ Discard", key=f"discard-{idx}"):
        try:
            assert workspace is not None
            workspace.reject(result.branch or "", result.base_branch or "main")
            st.session_state.resolved_branches[result.branch] = "discarded"
            st.rerun()
        except (WorkspaceError, AssertionError) as exc:
            st.error(f"Discard failed: {exc}")


for i, msg in enumerate(st.session_state.chat):
    with st.chat_message(msg["role"]):
        if result := msg.get("result"):
            render_result(IntegrationResult.model_validate(result), i)
        else:
            st.markdown(msg["content"])

if not st.session_state.chat:
    with st.chat_message("assistant"):
        st.markdown(
            "Hi! Pick or create a project in the sidebar, then tell me what to add, e.g.\n"
            "- *Add JWT login and signup endpoints*\n"
            "- *Add a dark-mode toggle to the navbar*\n"
            "- *Add Stripe checkout for the pricing page*\n\n"
            "I'll find a GitHub project that already does it in your stack and integrate "
            "its code into yours on a new branch."
        )


# --- new request ----------------------------------------------------------------------------
def resolve_source() -> RepoInfo | None:
    if manual_url.strip():
        name = parse_repo_url(manual_url)
        if not name:
            raise IntegrationError("That does not look like a GitHub repository URL.")
        return svc.github.get_repo(name)
    if source_choice in picked:
        return picked[source_choice]
    return None


def history() -> list[ChatMessage]:
    out: list[ChatMessage] = []
    for msg in st.session_state.chat:
        if msg["role"] == "user":
            out.append({"role": "user", "content": msg["content"]})
        elif msg.get("result"):
            out.append({"role": "assistant", "content": msg["result"]["plan"]["summary"]})
    return out


prompt = st.chat_input(
    "Describe the feature to integrate…" if workspace else "Open a project in the sidebar first",
    disabled=workspace is None,
)
if prompt and workspace is not None:
    past = history()
    st.session_state.chat.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        status = st.status("Integrating…", expanded=True)
        try:
            source = resolve_source()
            result = svc.engine.run(
                prompt,
                workspace,
                source_repo=source,
                reference_urls=[u.strip() for u in ref_text.splitlines() if u.strip()],
                history=past,
                dry_run=dry_run,
                progress=status.write,
            )
        except (IntegrationError, WorkspaceError, LLMError, SourceError) as exc:
            status.update(label="Integration failed", state="error", expanded=True)
            st.error(str(exc))
            st.session_state.chat.append({"role": "assistant", "content": f"❌ {exc}"})
        else:
            label = "Preview ready" if result.dry_run else f"Committed to {result.branch}"
            status.update(label=label, state="complete", expanded=False)
            st.session_state.chat.append(
                {
                    "role": "assistant",
                    "content": result.plan.summary,
                    "result": result.model_dump(mode="json"),
                }
            )
            st.rerun()
