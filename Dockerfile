# syntax=docker/dockerfile:1.7
# Multi-stage build: dependencies are compiled in "builder" and only the
# virtualenv is copied into a slim, non-root runtime image.

ARG PYTHON_VERSION=3.12

# ---------- builder ------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS builder
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# Copy only what the install needs so this layer is cached between code edits.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

# ---------- runtime ------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime
ARG VERSION=dev
ARG VCS_REF=unknown
LABEL org.opencontainers.image.title="appletforge" \
      org.opencontainers.image.description="Discover GitHub applets by stack and integrate them into your code" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.licenses="MIT"

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    LOG_JSON=true \
    WORKSPACE_ROOT=/data/workspaces \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    HOME=/home/app

# git: the integration engine commits to branches; tini: proper PID 1 signal handling
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates tini \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*' \
 && groupadd --gid 10001 app \
 && useradd --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app \
 && mkdir -p /data/workspaces \
 && chown -R app:app /data

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY --chown=app:app app ./app
COPY --chown=app:app .streamlit ./.streamlit

USER 10001
EXPOSE 8501 9108
VOLUME ["/data/workspaces"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-m", "appletforge.healthcheck"]

ENTRYPOINT ["tini", "--"]
CMD ["streamlit", "run", "app/main.py"]
