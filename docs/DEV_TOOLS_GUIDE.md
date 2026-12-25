# TMA Platform Dev Tools Command Guide

Quick reference for every developer tool used across the **TMA Platform** repository (`app/`, `migrations/`, `tests/`, `scripts/`, `nginx/`, `docker-compose.yml`, `.github/workflows/`).

---

## 1. Shortcuts (`make` & Windows `dev.ps1`)

| Task | Linux / Mac / Git Bash / WSL | Windows PowerShell |
| --- | --- | --- |
| List all shortcuts | `make help` | `.\dev.ps1 help` |
| Create `.env` from `.env.example` | `make setup` | `.\dev.ps1 setup` |
| Build Docker images (`web` & `test`) | `make install` | `.\dev.ps1 install` |
| Install git hooks (`pre-commit`) | `make hooks` | `.\dev.ps1 hooks` |
| Run all hooks manually | `make hooks-run` | `.\dev.ps1 hooks-run` |
| Run full test suite (`isolation` + `unit` + `integration` + `security_swarm`) | `make check` / `make test` | `.\dev.ps1 check` / `.\dev.ps1 test` |
| Offline CI gate (lint + hygiene + Bandit + Docker tests + E2E) | `make ci-local` | `.\dev.ps1 ci-local` |
| Clean test containers & Python caches | `make clean` | `.\dev.ps1 clean` |

---

## 2. Linting, Formatting, Security & Pre-commit

Repository configurations:
- **Python (`app/`, `tests/`):** `pyproject.toml` (`ruff` lint + formatting rules, `line-length = 100`, `target-version = "py311"`) and `.flake8` (`max-line-length = 100`, `extend-ignore = E203, W503`).
- **CI Test Gate (`.github/workflows/test.yml`):** syntax compile check (`python -m compileall app migrations tests`), `ruff check app tests`, `flake8 app migrations tests --count --select=E9,F63,F7,F82`, and the **P15 Hygiene Gate** (`tests/unit/test_p15_hygiene_and_rbac.py`, forbidding AI scaffolding/debug markers).
- **CI Security Gate (`.github/workflows/security-swarm.yml`):** `bandit -r app/ -ll -ii` (Medium/High SAST scan), `tests/security_swarm/`, and `tests/isolation/`.
- **Git hooks (`.pre-commit-config.yaml`):** YAML/JSON/private-key/whitespace checks + `ruff` + `flake8` + `bandit`.

| Tool | Command | Purpose |
| --- | --- | --- |
| **Core lint** | `make lint` / `.\dev.ps1 lint` | `compileall` + `ruff check` + `flake8` critical checks |
| **Blocking CI lint + hygiene** | `make lint-ci` / `.\dev.ps1 lint-ci` | `lint` + `tests/unit/test_p15_hygiene_and_rbac.py` |
| **Auto-format & fix** | `make fmt` / `.\dev.ps1 fmt` | `ruff check --fix` + `ruff format` |
| **Format check** | `make fmt-check` / `.\dev.ps1 fmt-check` | Non-mutating `ruff format --check` |
| **Bandit SAST scan** | `make bandit` / `.\dev.ps1 bandit` | `bandit -r app/ -ll -ii` |
| **Full security gate** | `make security` / `.\dev.ps1 security` | Bandit + `tests/isolation/` + `tests/security_swarm/` |
| **Pre-commit install** | `make hooks` / `.\dev.ps1 hooks` | Auto-run hooks on every `git commit` |
| **Pre-commit all files** | `make hooks-run` / `.\dev.ps1 hooks-run` | Run all configured hooks manually |

---

## 3. Testing (Offline Docker — `docker-compose.yml` `test` + `db_test`)

The `test` service runs against a real **PostgreSQL 15** container (`db_test` on `tmpfs`) with mocked external providers (Razorpay, WhatsApp, SendGrid, Twilio, MailHog), requiring zero live external network calls.

| Task | `make` | PowerShell |
| --- | --- | --- |
| Full suite (`isolation` + `unit` + `integration` + `security_swarm`) | `make test` / `make check` | `.\dev.ps1 test` / `.\dev.ps1 check` |
| Required CI **cross-tenant isolation** suite (TDR §10) | `make test-isolation` | `.\dev.ps1 test-isolation` |
| Unit tests (`tests/unit/`) | `make test-unit` | `.\dev.ps1 test-unit` |
| Integration tests (`tests/integration/`) | `make test-integration` | `.\dev.ps1 test-integration` |
| Adversarial security swarm (`tests/security_swarm/`) | `make test-security` | `.\dev.ps1 test-security` |
| PostgreSQL `SELECT ... FOR UPDATE` concurrency tests | `make test-concurrency` | `.\dev.ps1 test-concurrency` |
| E2E journey tests (`tests/e2e/`) | `make e2e` | `.\dev.ps1 e2e` |
| Full offline CI gate (`lint-ci` + `bandit` + `test` + `e2e`) | `make ci-local` | `.\dev.ps1 ci-local` |

---

## 4. Docker Compose & Databases (PostgreSQL 15 + MailHog)

| Task | `make` | PowerShell |
| --- | --- | --- |
| Start runtime stack (`db`, `mailhog`, `web`) | `make up` | `.\dev.ps1 up` |
| Stop runtime stack | `make down` | `.\dev.ps1 down` |
| Restart `web` container (pick up template/code changes) | `make restart` | `.\dev.ps1 restart` |
| Tail all logs | `make logs` | `.\dev.ps1 logs` |
| Tail service logs | `make logs-web` / `make logs-db` | `.\dev.ps1 logs-web` / `.\dev.ps1 logs-db` |
| Create Alembic migration | `make db-migrate MSG="add_table"` | `.\dev.ps1 db-migrate -Msg "add_table"` |
| Apply Alembic migrations | `make db-upgrade` | `.\dev.ps1 db-upgrade` |
| Seed live tenants & recruiter demo data | `make seed` | `.\dev.ps1 seed` |
| Validate `docker-compose.yml` & `docker-compose.prod.yml` | `make prod-config` | `.\dev.ps1 prod-config` |

### Local Development URLs
- **Tenant Zero Storefront / Login:** `http://tma.tenant0.localhost:5000/login` (or `http://localhost:5000`)
- **Tenant 1 (Apex Altitude Expeditions):** `http://tma.tenant1.localhost:5000/login`
- **Platform Admin Control Plane:** `http://platform.localhost:5000/platform/login`
- **MailHog SMTP Inspector:** `http://localhost:8025`

---

## 5. Git, Auto Commit Messages & GitHub Actions CI

```bash
make status              # git status -sb + last 5 commits
make tags                # list release tags
make commit-draft        # draft Conventional Commit message from git diff
make commit-auto         # commit staged changes with auto-generated message
make install-commit-hook # install .git/hooks/prepare-commit-msg
```

PowerShell equivalents: `.\dev.ps1 commit-draft`, `.\dev.ps1 commit-auto`, and `.\dev.ps1 install-commit-hook`.

- **Auto Commit Generator (`scripts/generate_commit_msg.py`):**
  - Inspects `git diff --cached` (or unstaged changes for preview in `commit-draft`) and generates a Conventional Commit message deterministically offline.
  - Optional AI mode: set `TMA_AI_COMMIT=1` with `GEMINI_API_KEY` or a local Ollama server (`OLLAMA_HOST` / `OLLAMA_MODEL`), falling back automatically to deterministic generation if offline.
  - With `prepare-commit-msg` installed, running `git commit` (without `-m`) automatically pre-fills the commit editor with the generated message.

- **CI Workflows:**
  - `.github/workflows/test.yml` runs on pushes/PRs to `master`, `main`, and `phase/**`: syntax check, `ruff`, `flake8`, P15 hygiene gate, mandatory `tests/isolation/`, `tests/unit/`, `tests/integration/`, and CLI seeding verification (`flask db upgrade`, `flask init-live-tenants`, `flask seed-recruiter-demo`).
  - `.github/workflows/security-swarm.yml` runs nightly and on PRs to `master`: P15 hygiene gate, `tests/security_swarm/`, `tests/isolation/`, `bandit -r app/ -ll -ii`, `pip-audit`, and OWASP ZAP staging baseline scan.
- **Windows Git tip:** If default `git` on `PATH` resolves to MinGit and hangs on push, use `.\dev.ps1 push` or full Git for Windows (`C:\Program Files\Git\cmd\git.exe`).
