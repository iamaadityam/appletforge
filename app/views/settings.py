import streamlit as st

from common import init_state, services, sidebar_status

init_state()
svc = services()
sidebar_status()

st.title("⚙️ Settings & health")
st.caption(
    "Configuration comes from environment variables (12-factor). Edit `.env` locally, "
    "a ConfigMap/Secret in Kubernetes, or `environment:` in docker-compose."
)

st.subheader("Dependency health")
if st.button("Run checks", type="primary"):
    with st.spinner("Checking LLM, GitHub and TinyFish…"):
        for name, (ok, detail) in svc.health().items():
            (st.success if ok else st.error)(f"**{name}**: {detail}")
else:
    st.caption("Calls each provider once with a cheap request.")

st.subheader("Effective configuration")
st.dataframe(
    [{"setting": k.upper(), "value": str(v)} for k, v in sorted(svc.settings.redacted().items())],
    hide_index=True,
    width="stretch",
)

st.subheader("Observability")
if svc.settings.metrics_enabled:
    st.markdown(
        f"Prometheus metrics are served on port **{svc.settings.metrics_port}** at `/metrics` "
        "(`appletforge_llm_requests_total`, `appletforge_llm_request_seconds`, "
        "`appletforge_integrations_total`, `appletforge_external_calls_total`, …). "
        "`docker compose --profile monitoring up` starts Prometheus + Grafana with a "
        "ready-made dashboard."
    )
else:
    st.write("Metrics are disabled (`METRICS_ENABLED=false`).")

st.subheader("Switching to a local model")
st.markdown(
    """
| Runtime | Settings |
|---|---|
| **Ollama** | `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, `OLLAMA_MODEL=qwen2.5-coder:7b` |
| **LM Studio / vLLM / llama.cpp** | `LLM_PROVIDER=openai_compat`, `OPENAI_COMPAT_BASE_URL=http://localhost:1234/v1`, `OPENAI_COMPAT_MODEL=<name>` |
| **OpenRouter / Groq / Together (hosted)** | `LLM_PROVIDER=openai_compat`, `OPENAI_COMPAT_BASE_URL=https://openrouter.ai/api/v1`, `OPENAI_COMPAT_API_KEY=…`, `OPENAI_COMPAT_MODEL=<name>` |
| **Claude (hosted, default)** | `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=…`, `CLAUDE_MODEL=claude-opus-5-5` |

Restart the app after changing them. `docker compose --profile local-llm up` also starts an
Ollama container next to the app.
"""
)
