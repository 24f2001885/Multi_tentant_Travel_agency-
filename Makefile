.PHONY: help setup install hooks hooks-run lint lint-ci fmt fmt-check bandit security \
        test check test-isolation test-unit test-integration test-security test-concurrency e2e ci-local \
        up down restart logs logs-web logs-db db-migrate db-upgrade seed prod-config clean status tags \
        commit-draft commit-auto install-commit-hook

PYTHON := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)

help:
	@echo ""
	@echo "TMA Platform — Dev Tools (Make)"
	@echo "Shortcuts & Setup:"
	@echo "  make setup             Create .env from .env.example if missing"
	@echo "  make install           Build Docker images (web + test)"
	@echo "  make hooks             Install pre-commit git hooks"
	@echo "  make hooks-run         Run all pre-commit hooks manually"
	@echo "  make clean             Remove caches and stop test containers"
	@echo ""
	@echo "Lint, Format & Security:"
	@echo "  make lint              Run syntax compileall, ruff, and flake8"
	@echo "  make lint-ci           Run blocking CI lint + P15 hygiene gate"
	@echo "  make fmt               Format app/ and tests/ with ruff"
	@echo "  make fmt-check         Check formatting without modifying files"
	@echo "  make bandit            Run Bandit SAST scan (app/ -ll -ii)"
	@echo "  make security          Run Bandit + isolation + security_swarm suites"
	@echo ""
	@echo "Testing (Offline Docker + Postgres 15):"
	@echo "  make test / check      Run isolation, unit, integration & security suites"
	@echo "  make test-isolation    Run cross-tenant isolation gate (TDR §10)"
	@echo "  make test-unit         Run unit tests"
	@echo "  make test-integration  Run integration tests"
	@echo "  make test-security     Run adversarial security swarm tests"
	@echo "  make test-concurrency  Run Postgres concurrency/race tests"
	@echo "  make e2e               Run E2E journey tests (tests/e2e/)"
	@echo "  make ci-local          Run full offline CI gate (lint + bandit + tests)"
	@echo ""
	@echo "Docker Compose & Database:"
	@echo "  make up                Start db, mailhog, and web"
	@echo "  make down              Stop Docker Compose stack"
	@echo "  make restart           Restart web container"
	@echo "  make logs              Tail logs for all services"
	@echo "  make logs-web          Tail web container logs"
	@echo "  make logs-db           Tail db container logs"
	@echo "  make db-migrate MSG=.. Create Alembic migration"
	@echo "  make db-upgrade        Apply Alembic migrations in web container"
	@echo "  make seed              Run init-live-tenants & seed-recruiter-demo"
	@echo "  make prod-config       Validate docker-compose.yml & docker-compose.prod.yml"
	@echo ""
	@echo "Git:"
	@echo "  make status              Show git status and last 5 commits"
	@echo "  make tags                List git tags"
	@echo "  make commit-draft        Draft Conventional Commit message from git diff"
	@echo "  make commit-auto         Commit staged changes with auto-generated message"
	@echo "  make install-commit-hook Install Git prepare-commit-msg hook"
	@echo ""

setup:
	@if [ ! -f .env ]; then cp .env.example .env && echo "Created .env from .env.example"; else echo ".env already exists"; fi

install:
	docker compose build

hooks:
	$(PYTHON) -m pre_commit install

hooks-run:
	$(PYTHON) -m pre_commit run --all-files

lint:
	$(PYTHON) -m compileall -q app migrations tests
	$(PYTHON) -m ruff check app tests
	$(PYTHON) -m flake8 app migrations tests --count --select=E9,F63,F7,F82 --show-source --statistics

lint-ci: lint
	$(PYTHON) -m pytest tests/unit/test_p15_hygiene_and_rbac.py -k test_no_ai_scaffolding_or_debug_markers_in_codebase -v --tb=short

fmt:
	$(PYTHON) -m ruff check --fix app tests
	$(PYTHON) -m ruff format app tests

fmt-check:
	$(PYTHON) -m ruff format --check app tests

bandit:
	$(PYTHON) -m bandit -r app/ -ll -ii

security: bandit
	docker compose run --rm test tests/isolation/ tests/security_swarm/ -v --tb=short

test check:
	docker compose run --rm test tests/isolation/ tests/unit/ tests/integration/ tests/security_swarm/ -v --tb=short

test-isolation:
	docker compose run --rm test tests/isolation/ -v --tb=short

test-unit:
	docker compose run --rm test tests/unit/ -v --tb=short

test-integration:
	docker compose run --rm test tests/integration/ -v --tb=short

test-security:
	docker compose run --rm test tests/security_swarm/ -v --tb=short

test-concurrency:
	docker compose run --rm test -k concurrency -v --tb=short

e2e:
	docker compose run --rm test tests/e2e/ -v --tb=short

ci-local: lint-ci bandit test e2e
	@echo "ALL LOCAL CI GATES PASSED."

up:
	docker compose up -d db mailhog web

down:
	docker compose down

restart:
	docker compose restart web

logs:
	docker compose logs -f --tail=100

logs-web:
	docker compose logs -f --tail=100 web

logs-db:
	docker compose logs -f --tail=100 db

db-migrate:
	@test -n "$(MSG)" || (echo "Usage: make db-migrate MSG=your_message" && exit 1)
	docker compose exec web flask db migrate -m "$(MSG)"

db-upgrade:
	docker compose exec web flask db upgrade

seed:
	docker compose exec web flask init-live-tenants
	docker compose exec web flask seed-recruiter-demo

prod-config:
	docker compose -f docker-compose.yml config --quiet
	@if [ -f .env.production ]; then docker compose -f docker-compose.prod.yml config --quiet; else echo "Skipping docker-compose.prod.yml (.env.production not present locally)."; fi
	@echo "Compose configs valid."

clean:
	find app migrations tests -type d -name "__pycache__" -exec rm -rf {} +
	rm -rf .pytest_cache .ruff_cache .coverage
	docker compose rm -f -s test db_test >/dev/null 2>&1 || true

status:
	git status -sb
	git log -n 5 --oneline

tags:
	git tag -l --sort=-v:refname

commit-draft:
	$(PYTHON) scripts/generate_commit_msg.py

commit-auto:
	@tmp=$$(mktemp) && $(PYTHON) scripts/generate_commit_msg.py --staged-only > "$$tmp" && cat "$$tmp" && git commit -F "$$tmp" && rm -f "$$tmp"

install-commit-hook:
	@printf '#!/bin/sh\nMSG_FILE="$$1"\nCOMMIT_SOURCE="$$2"\nif [ -x ".venv/Scripts/python.exe" ]; then PY=".venv/Scripts/python.exe"; elif [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; elif command -v python3 >/dev/null 2>&1; then PY="python3"; else PY="python"; fi\n"$$PY" scripts/generate_commit_msg.py --hook "$$MSG_FILE" --source "$$COMMIT_SOURCE"\n' > .git/hooks/prepare-commit-msg
	@chmod +x .git/hooks/prepare-commit-msg
	@echo "Installed Git prepare-commit-msg hook at .git/hooks/prepare-commit-msg"
