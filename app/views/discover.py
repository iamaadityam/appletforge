import streamlit as st

from appletforge.discovery import CATALOG
from appletforge.llm import LLMError
from appletforge.models import RepoInfo, RepoSource, SearchQuery
from appletforge.sources import SourceError
from common import init_state, repo_header, select_repo, services, sidebar_status

init_state()
svc = services()
sidebar_status()

st.title("🔎 Discover applets")
st.caption(
    "Search GitHub (REST API) and the open web (TinyFish Search) for pre-built applets "
    "that implement a feature in your tech stack."
)

STACK_OPTIONS = [t.label for t in CATALOG]
UPDATED = {"Any time": None, "Last year": 365, "Last 2 years": 730, "Last 3 years": 1095}

with st.form("search"):
    feature = st.text_input(
        "What should the applet do?",
        placeholder="e.g. kanban board with drag and drop, JWT auth, stripe checkout",
    )
    stack = st.multiselect(
        "Tech stack (pick or type your own)",
        STACK_OPTIONS,
        accept_new_options=True,
        placeholder="Python, FastAPI, React, PostgreSQL…",
    )
    c1, c2, c3, c4 = st.columns(4)
    min_stars = c1.number_input("Min stars", 0, 100_000, 10, step=5)
    updated = c2.selectbox("Updated", list(UPDATED), index=2)
    max_results = c3.slider("Max results", 5, 50, 20)
    use_tinyfish = c4.toggle(
        "TinyFish web search",
        value=svc.tinyfish.enabled,
        disabled=not svc.tinyfish.enabled,
        help="Needs TINYFISH_API_KEY",
    )
    submitted = st.form_submit_button("Search", type="primary", width="stretch")


def current_query(feat: str) -> SearchQuery:
    return SearchQuery(
        feature=feat,
        stack=stack,
        min_stars=int(min_stars),
        max_results=max_results,
        updated_within_days=UPDATED[updated],
        use_tinyfish=use_tinyfish,
    )


if submitted:
    if len(feature.strip()) < 2:
        st.warning("Describe the feature you are looking for.")
    else:
        query = current_query(feature.strip())
        with st.spinner("Searching GitHub and the web…"):
            try:
                st.session_state.discovery = svc.discovery.search(query)
                st.session_state.last_query = query
            except SourceError as exc:
                st.error(str(exc))

with st.expander("🐟 Scrape a curated list (awesome-list, blog post) with TinyFish Fetch"):
    list_url = st.text_input(
        "Page URL", placeholder="https://github.com/vinta/awesome-python", key="list_url"
    )
    if st.button("Scrape list", disabled=not svc.tinyfish.enabled):
        if not list_url.startswith("https://"):
            st.warning("Enter an https:// URL.")
        else:
            query = current_query(feature.strip() or "applet")
            with st.spinner("TinyFish is reading the page…"):
                try:
                    st.session_state.discovery = svc.discovery.scrape_list(list_url, query)
                    st.session_state.last_query = query
                except SourceError as exc:
                    st.error(str(exc))
    if not svc.tinyfish.enabled:
        st.caption("Set `TINYFISH_API_KEY` to enable scraping.")

result = st.session_state.discovery
query: SearchQuery | None = st.session_state.last_query
if result is None:
    st.info("Run a search to see matching applets.")
    st.stop()

for warning in result.warnings:
    st.warning(warning)
with st.expander(f"Search details · {len(result.queries)} queries"):
    for q in result.queries:
        st.code(q, language=None)
    if result.stack:
        st.write("Resolved stack:", ", ".join(f"`{t.label}`" for t in result.stack))

st.subheader(f"{len(result.repos)} applets found")
if not result.repos:
    st.write("Nothing matched. Loosen the filters (fewer stack items, lower min stars).")


def render_repo(i: int, repo: RepoInfo) -> None:
    with st.container(border=True):
        repo_header(repo)
        st.progress(
            min(repo.stack_score, 1.0),
            text=f"Stack match {repo.stack_score:.0%}"
            + (f" · {', '.join(repo.matched_stack)}" if repo.matched_stack else ""),
        )
        badges = " ".join(f"`{t}`" for t in repo.topics[:8])
        via = " + ".join(
            "GitHub search" if s == RepoSource.GITHUB_API else "TinyFish web" for s in repo.sources
        )
        st.caption(f"{badges}  \nFound via {via} · rank score {repo.rank_score:.2f}")
        b1, b2, b3 = st.columns(3)
        picked = repo.full_name in st.session_state.selected_repos
        if b1.button(
            "✅ Picked" if picked else "➕ Use",
            key=f"use-{i}",
            disabled=picked,
            help="Use this repo as the source in the Integrate chat",
            width="stretch",
        ):
            select_repo(repo)
            st.rerun()
        fit = b2.button("🧠 Fit check", key=f"fit-{i}", width="stretch")
        scout = b3.button(
            "🐟 Scout",
            key=f"scout-{i}",
            disabled=not svc.tinyfish.enabled,
            help="A TinyFish browser agent reads the repo page and lists its features",
            width="stretch",
        )
        if fit and query is not None:
            with st.spinner(f"{svc.llm.name} is reviewing {repo.full_name}…"):
                try:
                    st.session_state.fit_reports[repo.full_name] = svc.discovery.assess_fit(
                        repo, query
                    )
                except LLMError as exc:
                    st.error(str(exc))
        if scout:
            with st.spinner("TinyFish agent is browsing the repo (can take a minute)…"):
                try:
                    st.session_state.scout_reports[repo.full_name] = svc.discovery.scout(repo)
                except SourceError as exc:
                    st.error(str(exc))
        if report := st.session_state.fit_reports.get(repo.full_name):
            with st.expander("🧠 AI fit check", expanded=True):
                st.markdown(report)
        if scouted := st.session_state.scout_reports.get(repo.full_name):
            with st.expander("🐟 TinyFish scout report", expanded=True):
                st.write(scouted.get("summary", ""))
                for feat in scouted.get("features", []):
                    st.markdown(f"- {feat}")
                if steps := scouted.get("setup_steps"):
                    st.markdown("**Setup**")
                    st.markdown("\n".join(f"1. {s}" for s in steps))
                if demo := scouted.get("demo_url"):
                    st.link_button("Open demo", demo)


for idx, repo in enumerate(result.repos):
    render_repo(idx, repo)

if st.session_state.selected_repos:
    st.divider()
    st.success(f"{len(st.session_state.selected_repos)} repo(s) ready for integration.")
    st.page_link("views/integrate.py", label="Go to the integration chat", icon="🤖")
