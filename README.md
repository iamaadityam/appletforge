# 🔨 Applet Forge

**Find pre-built applets on GitHub for your tech stack, then let a chatbot integrate
their features straight into your code.**

Most AI coding assistants answer "add JWT login" with *"install library X and paste
this snippet"*. Applet Forge does the work instead. It finds a GitHub project that
already implements the feature in your stack, reads the relevant source files, adapts
them to your project and commits the result on a reviewable git branch, with an
attribution and a license check.

| | |
|---|---|
| **Frontend** | Streamlit (multi-page: Discover, Integrate chat, Settings & health) |
| **LLM** | Claude (`claude-opus-5-5`) through the Anthropic SDK today; Ollama, LM Studio, vLLM or any OpenAI-compatible endpoint by changing one env var |
| **Web scraping** | TinyFish: **Search** (find applets on the open web), **Fetch** (READMEs, awesome-lists, docs as Markdown), **Agent** (browser agent that scouts a repo page) |
| **Code source** | GitHub REST API: search, repo metadata, file trees, raw files |
| **DevOps** | Docker (multi-stage, non-root), Compose profiles, Kubernetes + Kustomize overlays, GitLab CI/CD (GitHub Actions mirror), Prometheus + Grafana, pre-commit, Dependabot |

---

## How it works

```mermaid
flowchart LR
    U[User] -->|feature + stack| D[Discover page]
    D --> GH[(GitHub search API)]
    D --> TS[(TinyFish Search)]
    D -->|ranked applets| U
    U -->|"Add JWT login"| C[Integrate chat]
    C --> E[Integration engine]
    E -->|1. analyze| P[Your project<br/>git workspace]
    E -->|2. pick source repo| GH
    E -->|3. LLM picks files<br/>4. download| GH
    E -->|optional docs| TF[(TinyFish Fetch)]
    E -->|5-6. plan + full file contents| L{{LLM provider<br/>Claude / Ollama / local}}
    E -->|7. validate, license check,<br/>commit on forge/* branch| P
    P -->|diff, merge / discard| U
```

1. **Discover**: you describe a feature and pick a stack (`FastAPI`, `React`, `Postgres`…).
   Applet Forge runs a few complementary GitHub searches plus a TinyFish web search,
   merges and de-duplicates the results, and ranks them by
   `0.45·stack match + 0.25·feature relevance + 0.2·stars + 0.1·freshness`.
   Each result can get an **AI fit check** (LLM reads the README) or a **TinyFish
   scout** (a browser agent lists features, setup steps and demo links).
2. **Integrate**: in the chat you open a project (existing folder, `git clone`, or new),
   optionally pin a source repo from Discover, and describe what you want. The engine:
   - analyzes your project (file tree, detected stack, manifests),
   - picks the source repo (yours, or the top search hit),
   - asks the LLM which source files implement the feature and downloads them,
   - scrapes any reference URLs with TinyFish Fetch,
   - asks the LLM which of *your* files it must read,
   - asks the LLM for a structured plan with **complete file contents**, dependency
     updates and post-install steps,
   - validates every path (no `../`, no `.git`, no `.env`, no lockfiles), checks the
     source license, and **commits on a new `forge/<feature>-<timestamp>` branch**.
3. **Review**: the chat shows the summary, changed files, dependencies, next steps and the
   full diff. **Merge** it into your branch or **Discard** it with one click. Every
   integration also appends to `THIRD_PARTY_NOTICES.md`.

*Dry run* mode previews the diff without writing anything.

---

## Quick start (local)

Requires Python 3.11+ and git.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env   # then fill in the keys you have
streamlit run app/main.py
```

Open http://localhost:8501.

**Credentials**

| Variable | Needed for | Where to get it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude (default LLM) | On your own machine you can skip the key: run `ant auth login` (browser sign-in to the Claude Console). Containers and servers need a key from the Claude Console. |
| `TINYFISH_API_KEY` | web search, page scraping, scout agent | https://agent.tinyfish.ai/api-keys. Without it, discovery uses GitHub only. |
| `GITHUB_TOKEN` | optional: rate limit 60 → 5000 req/h | GitHub → Settings → Developer settings → fine-grained token, public read-only |

The chatbot can only write inside `WORKSPACE_ROOT` (default `./workspaces`). Clone or
create projects there from the Integrate sidebar.

### Switching to a local model

The LLM layer is a strategy interface (`appletforge.llm.LLMProvider`), so changing models is a
configuration change:

```bash
# Ollama
LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5-coder:7b       # ollama pull qwen2.5-coder:7b

# LM Studio / vLLM / llama.cpp server, or a hosted OpenAI-compatible API (OpenRouter, Groq…)
LLM_PROVIDER=openai_compat
OPENAI_COMPAT_BASE_URL=http://localhost:1234/v1
OPENAI_COMPAT_MODEL=<model name>
```

All prompts use JSON-schema structured output that Claude, Ollama (≥ 0.5) and most
OpenAI-compatible servers accept, plus a tolerant JSON parser for small local models that
wrap their answers in prose. Expect noticeably weaker integrations from small local models
than from Claude.

---

## DevOps concepts in this project

| Concept | Where |
|---|---|
| **12-factor config**: all settings from env vars, secrets never in code | [`config.py`](src/appletforge/config.py), [`.env.example`](.env.example), [`k8s/base/configmap.yaml`](k8s/base/configmap.yaml) |
| **Containerization**: multi-stage build, slim base, non-root UID 10001, `tini` as PID 1, OCI labels, `HEALTHCHECK` | [`Dockerfile`](Dockerfile), [`.dockerignore`](.dockerignore) |
| **Environment parity**: Compose with opt-in profiles (`local-llm`, `monitoring`) | [`docker-compose.yml`](docker-compose.yml) |
| **Orchestration**: Deployment with startup/readiness/liveness probes, resource limits, restricted Pod Security, read-only root FS, PVC, Service, Ingress | [`k8s/base`](k8s/base) |
| **Config per environment**: Kustomize overlays (dev: debug logging; prod: HPA, PDB, RWX storage, sticky sessions, rolling updates) | [`k8s/overlays`](k8s/overlays) |
| **CI (GitLab)**: one pipeline per change (`workflow:rules`), DAG with `needs`, pip cache, lint + format + type-check with a Code Quality report, tests on a Python `parallel:matrix` with JUnit + Cobertura coverage in the MR, coverage gate, Bandit, pip-audit, GitLab SAST + Secret Detection templates, kubeconform, checksum-verified tool downloads | [`.gitlab-ci.yml`](.gitlab-ci.yml) |
| **Build once, promote**: Docker-in-Docker build with registry layer cache, container smoke test, push by commit SHA, Trivy scan (GitLab container-scanning report + CycloneDX SBOM, gate on fixable CRITICAL), then re-tag the *same* image as `latest` / `vX.Y.Z` | [`.gitlab-ci.yml`](.gitlab-ci.yml) |
| **CD (GitLab)**: semver tag → manual approval → `production` environment, serialized with `resource_group` → image pinned by digest (`dotenv` artifact) → rollout wait → automatic `rollout undo` on failure or failed smoke test → manual rollback job → GitLab Release | [`.gitlab-ci.yml`](.gitlab-ci.yml) |
| **GitHub Actions mirror** of the same CI/CD (interim; GitLab is the primary pipeline) | [`.github/workflows/`](.github/workflows) |
| **Observability**: JSON structured logs, Prometheus metrics (LLM latency/tokens/errors, external calls, integrations), provisioned Grafana dashboard | [`metrics.py`](src/appletforge/metrics.py), [`logging_setup.py`](src/appletforge/logging_setup.py), [`deploy/`](deploy) |
| **Shift-left & supply chain**: pre-commit (ruff, gitleaks, private-key detection), Dependabot for pip, Actions, Docker and Compose | [`.pre-commit-config.yaml`](.pre-commit-config.yaml), [`.github/dependabot.yml`](.github/dependabot.yml) |
| **GitOps-style change management**: every AI change is a commit on its own branch, reviewed as a diff, merged or discarded; failed applies roll back automatically | [`workspace.py`](src/appletforge/integration/workspace.py) |
| **Resilience**: retries with exponential backoff for transient HTTP errors, rate-limit detection, graceful degradation when TinyFish is down | [`sources/http.py`](src/appletforge/sources/http.py) |
| **Dependency injection & testability**: one composition root; every client accepts a mock transport | [`services.py`](src/appletforge/services.py), [`tests/`](tests) |

### Make targets

`make help` lists them all (use Git Bash or WSL on Windows):

```
make install        # editable install + pre-commit hooks
make check          # lint + typecheck + tests + security (what CI runs)
make run            # streamlit on :8501
make docker-build   # build the image
make up             # compose: app
make up-local-llm   # compose: app + Ollama
make up-monitoring  # compose: app + Prometheus (:9090) + Grafana (:3000)
make k8s-dev        # deploy the dev overlay to the current kube context
```

### Docker

```bash
docker build -t appletforge:dev .
docker run --rm -p 8501:8501 -p 9108:9108 --env-file .env -v appletforge-ws:/data/workspaces appletforge:dev
```

### Kubernetes (kind / minikube / Docker Desktop)

```bash
docker build -t appletforge:dev .
kind load docker-image appletforge:dev            # or: minikube image load appletforge:dev
kubectl apply -k k8s/overlays/dev
kubectl -n appletforge create secret generic appletforge-secrets \
  --from-literal=ANTHROPIC_API_KEY=... --from-literal=TINYFISH_API_KEY=...
kubectl -n appletforge rollout restart deploy/appletforge
kubectl -n appletforge port-forward svc/appletforge 8501:80
```

Secrets are created out-of-band on purpose. In a real cluster, use Sealed Secrets or
External Secrets instead.

### CI/CD setup on GitLab

1. Push to a GitLab project. The pipeline runs on every push, merge request and
   `v*.*.*` tag. On GitLab.com, shared runners need a verified account, and the
   Free tier includes a monthly quota of compute minutes.
2. In merge requests you get test results, coverage and Code Quality findings.
   The SAST, secret-detection, container-scanning and SBOM reports are stored as
   job artifacts; GitLab's security dashboards for them need the Ultimate tier.
3. Images go to the project's Container Registry (Deploy → Container Registry) as
   `:<commit-sha>`, and are promoted to `:latest` from the default branch and
   `:vX.Y.Z` from release tags. Add a cleanup policy there to expire old SHA tags.
4. To enable deployments, under Settings → CI/CD → Variables add either
   - `KUBE_CONFIG`: type **File**, a kubeconfig with rights on the `appletforge`
     namespace; or
   - `KUBE_CONTEXT`: the context of a GitLab agent for Kubernetes
     (`<group>/<project>:<agent>`).

   Optionally add `APP_URL` for the post-deploy smoke test. If you mark these
   variables *Protected*, also protect the `v*` tags (Settings → Repository →
   Protected tags) so that release pipelines can read them. For a private
   registry, create a deploy token named `gitlab-deploy-token` with
   `read_registry`; the deploy job turns it into the cluster's image-pull secret.
5. Set the host in the Ingress patch in `k8s/overlays/prod/kustomization.yaml`.
6. Tag a release with `git tag v0.1.0 && git push --tags`, then press ▶ on
   `deploy-production` to approve it. `rollback-production` undoes the last
   rollout, and GitLab's environment page can also re-deploy any earlier
   release.

The GitHub Actions workflows in `.github/workflows/` do the same jobs (they publish
to GHCR and use a `KUBE_CONFIG_B64` secret) and stay as a mirror for now.

---

## Project layout

```
app/                    Streamlit UI (main.py + views/)
src/appletforge/
  config.py             env-driven settings
  llm/                  provider interface + Anthropic, Ollama, OpenAI-compatible
  sources/              GitHub and TinyFish clients (retries, metrics)
  discovery/            stack catalog, query building, ranking, search service
  integration/          workspace (git), project analysis, prompts, engine, licenses
  metrics.py            Prometheus metrics      logging_setup.py   JSON logs
  services.py           composition root        healthcheck.py     container probe
tests/                  pytest suite (mocked HTTP, real git in temp dirs)
k8s/                    Kustomize base + dev/prod overlays
deploy/                 Prometheus + Grafana provisioning
.gitlab-ci.yml          GitLab CI/CD pipeline (primary)
.github/                GitHub Actions mirror, Dependabot
```

## Testing

```bash
pytest                 # 70+ tests, no network or API keys needed
pytest --cov           # coverage gate: 75%
```

## Safety notes

- The bot writes only inside `WORKSPACE_ROOT`, refuses absolute paths, `..`, `.git`,
  `.env` files and lockfiles, and refuses to start on a dirty working tree, so every
  integration stays one reviewable, revertible commit.
- Code copied from other repositories carries their license. Applet Forge flags
  unlicensed and copyleft sources, but checking the terms is still your job.
- Generated code is not executed by Applet Forge. Review and test it before merging.
- With the default `CLAUDE_REFUSAL_FALLBACK=true`, a request Claude declines is retried
  on another Claude model server-side instead of failing. Set it to `false` to disable.
