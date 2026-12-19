import streamlit as st

from common import init_state, services, sidebar_status

init_state()
svc = services()
sidebar_status()

st.title("🔨 Applet Forge")
st.subheader("Find pre-built applets on GitHub for your stack, then forge them into your code.")

st.markdown(
    """
Most AI coding assistants tell you *which library to install* or paste a snippet for
you to wire up. **Applet Forge integrates instead**: it finds a repository that already
implements the feature in your tech stack, reads the relevant source files, adapts them to
your project's conventions and commits the result on a reviewable git branch.
"""
)

c1, c2, c3 = st.columns(3)
with c1, st.container(border=True):
    st.markdown("### 1 · Discover")
    st.write(
        "Search GitHub and the open web (TinyFish) for applets that match a feature *and* "
        "your stack. Results are ranked by stack match, relevance, stars and freshness."
    )
    st.page_link("views/discover.py", label="Discover", icon="🔎")
with c2, st.container(border=True):
    st.markdown("### 2 · Integrate")
    st.write(
        "Tell the chatbot what you want. It picks the source files, adapts them to your "
        "code, updates dependency manifests and wires everything in."
    )
    st.page_link("views/integrate.py", label="Open chat", icon="🤖")
with c3, st.container(border=True):
    st.markdown("### 3 · Review & merge")
    st.write(
        "Every integration is one commit on a `forge/*` branch with a full diff, license "
        "check and attribution. Merge it or throw it away with one click."
    )
    st.page_link("views/settings.py", label="Settings", icon="⚙️")

st.divider()
left, right = st.columns(2)
with left:
    st.markdown("#### Current setup")
    st.markdown(
        f"""
| Component | Value |
|---|---|
| LLM provider | `{svc.llm.name}` |
| Model | `{svc.llm.model}` |
| TinyFish web scraping | {"enabled" if svc.tinyfish.enabled else "disabled (set `TINYFISH_API_KEY`)"} |
| GitHub API | {"token" if svc.github.authenticated else "anonymous (60 req/h)"} |
| Workspace root | `{svc.settings.workspace_root}` |
| Environment | `{svc.settings.app_env}` |
"""
    )
with right:
    st.markdown("#### Going local")
    st.write(
        "The model layer is a plug-in. Switch to a model running on your own machine "
        "without touching code:"
    )
    st.code(
        "LLM_PROVIDER=ollama\nOLLAMA_MODEL=qwen2.5-coder:7b\n"
        "# or any OpenAI-compatible server (LM Studio, vLLM, llama.cpp):\n"
        "# LLM_PROVIDER=openai_compat\n# OPENAI_COMPAT_BASE_URL=http://localhost:1234/v1",
        language="bash",
    )
