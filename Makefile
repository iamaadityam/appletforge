# Developer workflow shortcuts. On Windows run them from Git Bash or WSL,
# or copy the command after the target name into PowerShell.

PY       ?= python
IMAGE    ?= appletforge
VERSION  ?= $(shell git describe --tags --always --dirty 2>/dev/null || echo dev)

.DEFAULT_GOAL := help
.PHONY: help venv install lint format typecheck test cov security check run \
        docker-build docker-run up up-local-llm up-monitoring down k8s-render k8s-dev clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

venv: ## Create .venv
	$(PY) -m venv .venv

install: ## Install the app + dev tools (editable)
	pip install -e ".[dev]"
	pre-commit install || true

lint: ## Ruff lint + format check
	ruff check .
	ruff format --check .

format: ## Auto-fix lint and format
	ruff check --fix .
	ruff format .

typecheck: ## Mypy
	mypy src

test: ## Run the test suite
	pytest

cov: ## Tests with coverage report
	pytest --cov --cov-report=term-missing --cov-report=html

security: ## Bandit SAST + pip-audit dependency scan
	bandit -c pyproject.toml -r src app
	pip-audit --skip-editable

check: lint typecheck test security ## Everything CI runs (except Docker)

run: ## Start Streamlit locally on :8501
	streamlit run app/main.py

docker-build: ## Build the container image
	docker build --build-arg VERSION=$(VERSION) --build-arg VCS_REF=$$(git rev-parse --short HEAD 2>/dev/null || echo none) -t $(IMAGE):$(VERSION) -t $(IMAGE):dev .

docker-run: ## Run the image with .env
	docker run --rm -p 8501:8501 -p 9108:9108 --env-file .env -v appletforge-ws:/data/workspaces $(IMAGE):dev

up: ## docker compose: app only
	docker compose up --build -d

up-local-llm: ## docker compose: app + Ollama
	docker compose --profile local-llm up --build -d

up-monitoring: ## docker compose: app + Prometheus + Grafana
	docker compose --profile monitoring up --build -d

down: ## Stop all compose services
	docker compose --profile local-llm --profile monitoring down

k8s-render: ## Render both overlays
	kubectl kustomize k8s/overlays/dev
	kubectl kustomize k8s/overlays/prod

k8s-dev: ## Deploy to the current kube context (kind/minikube)
	kubectl apply -k k8s/overlays/dev
	kubectl -n appletforge rollout status deploy/appletforge

clean: ## Remove caches and build output
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov coverage.xml junit.xml build dist *.egg-info
