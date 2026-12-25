<#
.SYNOPSIS
    TMA Platform Dev Tools Runner (Windows PowerShell)
.DESCRIPTION
    Mirrors Makefile shortcuts for local & Dockerized PostgreSQL development,
    linting, security scanning, database migrations, seeding, and CI gates.
.EXAMPLE
    .\dev.ps1 help
    .\dev.ps1 ci-local
    .\dev.ps1 db-migrate -Msg "add_feature"
#>
param(
    [Parameter(Position = 0)]
    [string]$Task = "help",
    [string]$Msg = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

function Get-PythonExe {
    $venvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) { return $venvPy }
    return "python"
}

function Invoke-Step {
    param([string]$Label, [scriptblock]$Block)
    Write-Host "==> $Label" -ForegroundColor Cyan
    & $Block
    if ($LASTEXITCODE -ne 0) {
        throw "Step failed ($LASTEXITCODE): $Label"
    }
}

$Py = Get-PythonExe

switch ($Task.ToLowerInvariant()) {
    "help" {
        Write-Host ""
        Write-Host "TMA Platform — Dev Tools (PowerShell)" -ForegroundColor White
        Write-Host "Usage: .\dev.ps1 <task> [-Msg <message>]"
        Write-Host ""
        Write-Host "Shortcuts & Setup:"
        Write-Host "  help              List all available tasks"
        Write-Host "  setup             Create .env from .env.example if missing"
        Write-Host "  install           Build Docker images (web + test)"
        Write-Host "  install-devtools  Install local .venv lint, security, SQL & HTML devtools"
        Write-Host "  hooks             Install pre-commit git hooks"
        Write-Host "  hooks-run         Run all pre-commit hooks manually"
        Write-Host "  clean             Remove caches and stop orphan test containers"
        Write-Host ""
        Write-Host "Lint, Format & Security:"
        Write-Host "  lint              Run syntax compileall, ruff, and flake8"
        Write-Host "  lint-ci           Run blocking CI lint + P15 hygiene gate"
        Write-Host "  sql-lint          Run sqlfluff PostgreSQL linter on migrations"
        Write-Host "  html-lint         Run djlint Jinja2/HTML check on app/templates"
        Write-Host "  audit-deps        Run pip-audit vulnerability scan on installed packages"
        Write-Host "  fmt               Format app/ and tests/ with ruff"
        Write-Host "  fmt-check         Check formatting without modifying files"
        Write-Host "  bandit            Run Bandit SAST scan (app/ -ll -ii)"
        Write-Host "  security          Run Bandit + isolation + security_swarm suites"
        Write-Host ""
        Write-Host "Testing (Offline Docker + Postgres 15):"
        Write-Host "  test / check      Run isolation, unit, integration & security suites"
        Write-Host "  test-isolation    Run cross-tenant isolation gate (TDR §10)"
        Write-Host "  test-unit         Run unit tests"
        Write-Host "  test-integration  Run integration tests"
        Write-Host "  test-security     Run adversarial security swarm tests"
        Write-Host "  test-concurrency  Run Postgres concurrency/race tests"
        Write-Host "  e2e               Run E2E journey tests (tests/e2e/)"
        Write-Host "  ci-local          Run full offline CI gate (lint + bandit + tests)"
        Write-Host ""
        Write-Host "Docker Compose & Database:"
        Write-Host "  up                Start db, mailhog, and web in background"
        Write-Host "  down              Stop Docker Compose stack"
        Write-Host "  restart           Restart web container"
        Write-Host "  logs              Tail logs for all services"
        Write-Host "  logs-web          Tail web container logs"
        Write-Host "  logs-db           Tail db container logs"
        Write-Host "  db-migrate        Create Alembic migration (-Msg required)"
        Write-Host "  db-upgrade        Apply Alembic migrations in web container"
        Write-Host "  seed              Run init-live-tenants & seed-recruiter-demo"
        Write-Host "  prod-config       Validate docker-compose.yml & docker-compose.prod.yml"
        Write-Host ""
        Write-Host "Git:"
        Write-Host "  status            Show git status and last 5 commits"
        Write-Host "  tags              List git tags"
        Write-Host "  commit-draft      Draft Conventional Commit message from git diff"
        Write-Host "  commit-auto       Commit staged changes with auto-generated message"
        Write-Host "  install-commit-hook Install Git prepare-commit-msg hook"
        Write-Host "  push              Push current branch to origin"
        Write-Host ""
    }

    "setup" {
        if (-not (Test-Path ".env")) {
            Copy-Item ".env.example" ".env"
            Write-Host "Created .env from .env.example" -ForegroundColor Green
        } else {
            Write-Host ".env already exists; leaving untouched." -ForegroundColor Yellow
        }
    }

    "install" {
        Invoke-Step "Building Docker images (web + test)" {
            docker compose build
        }
    }

    "install-devtools" {
        Invoke-Step "Installing local dev & CI tools (ruff, flake8, bandit, pre-commit, sqlfluff, djlint, pip-audit)" {
            & $Py -m pip install --upgrade -r requirements-test.txt
        }
    }

    "hooks" {
        Invoke-Step "Installing pre-commit hooks" {
            & $Py -m pre_commit install
        }
    }

    "hooks-run" {
        Invoke-Step "Running pre-commit hooks on all files" {
            & $Py -m pre_commit run --all-files
        }
    }

    "lint" {
        Invoke-Step "Syntax check (compileall)" {
            & $Py -m compileall -q app migrations tests
        }
        Invoke-Step "Ruff check" {
            & $Py -m ruff check app tests
        }
        Invoke-Step "Flake8 critical checks" {
            & $Py -m flake8 app migrations tests --count --select=E9,F63,F7,F82 --show-source --statistics
        }
    }

    "lint-ci" {
        & $PSCommandPath lint
        Invoke-Step "P15 Hygiene Gate (no AI scaffolding / debug markers)" {
            & $Py -m pytest tests/unit/test_p15_hygiene_and_rbac.py -k test_no_ai_scaffolding_or_debug_markers_in_codebase -v --tb=short
        }
    }

    "fmt" {
        Invoke-Step "Ruff fix & format" {
            & $Py -m ruff check --fix app tests
            & $Py -m ruff format app tests
        }
    }

    "fmt-check" {
        Invoke-Step "Ruff format check" {
            & $Py -m ruff format --check app tests
        }
    }

    "bandit" {
        Invoke-Step "Bandit SAST scan (app/ -ll -ii)" {
            & $Py -m bandit -r app/ -ll -ii
        }
    }

    "sql-lint" {
        Invoke-Step "SQLFluff PostgreSQL lint on migrations" {
            & $Py -m sqlfluff lint migrations/versions --dialect postgres
        }
    }

    "html-lint" {
        Invoke-Step "djLint Jinja2/HTML check on app/templates" {
            & $Py -m djlint app/templates --profile=jinja --lint
        }
    }

    "audit-deps" {
        Invoke-Step "Dependency CVE audit (pip-audit)" {
            & $Py -m pip_audit --progress-spinner=off
        }
    }

    "security" {
        & $PSCommandPath bandit
        Invoke-Step "Isolation & Security Swarm suites (Docker Postgres)" {
            docker compose run --rm test tests/isolation/ tests/security_swarm/ -v --tb=short
        }
    }

    { $_ -in "test", "check" } {
        Invoke-Step "Running full Docker Postgres test suite" {
            docker compose run --rm test tests/isolation/ tests/unit/ tests/integration/ tests/security_swarm/ -v --tb=short
        }
    }

    "test-isolation" {
        Invoke-Step "Running cross-tenant isolation gate (Docker Postgres)" {
            docker compose run --rm test tests/isolation/ -v --tb=short
        }
    }

    "test-unit" {
        Invoke-Step "Running unit tests (Docker Postgres)" {
            docker compose run --rm test tests/unit/ -v --tb=short
        }
    }

    "test-integration" {
        Invoke-Step "Running integration tests (Docker Postgres)" {
            docker compose run --rm test tests/integration/ -v --tb=short
        }
    }

    "test-security" {
        Invoke-Step "Running security swarm tests (Docker Postgres)" {
            docker compose run --rm test tests/security_swarm/ -v --tb=short
        }
    }

    "test-concurrency" {
        Invoke-Step "Running concurrency race tests (Docker Postgres)" {
            docker compose run --rm test -k concurrency -v --tb=short
        }
    }

    "e2e" {
        Invoke-Step "Running E2E journey tests (Docker Postgres)" {
            docker compose run --rm test tests/e2e/ -v --tb=short
        }
    }

    "ci-local" {
        & $PSCommandPath lint-ci
        & $PSCommandPath bandit
        & $PSCommandPath test
        & $PSCommandPath e2e
        Write-Host "ALL LOCAL CI GATES PASSED." -ForegroundColor Green
    }

    "up" {
        Invoke-Step "Starting Docker stack (db, mailhog, web)" {
            docker compose up -d db mailhog web
        }
    }

    "down" {
        Invoke-Step "Stopping Docker stack" {
            docker compose down
        }
    }

    "restart" {
        Invoke-Step "Restarting web service" {
            docker compose restart web
        }
    }

    "logs" {
        docker compose logs -f --tail=100
    }

    "logs-web" {
        docker compose logs -f --tail=100 web
    }

    "logs-db" {
        docker compose logs -f --tail=100 db
    }

    "db-migrate" {
        if (-not $Msg) {
            throw "Please provide a migration message: .\dev.ps1 db-migrate -Msg `"your_message`""
        }
        Invoke-Step "Creating Alembic migration: $Msg" {
            docker compose exec web flask db migrate -m $Msg
        }
    }

    "db-upgrade" {
        Invoke-Step "Applying Alembic migrations" {
            docker compose exec web flask db upgrade
        }
    }

    "seed" {
        Invoke-Step "Seeding live tenants and recruiter demo data" {
            docker compose exec web flask init-live-tenants
            docker compose exec web flask seed-recruiter-demo
        }
    }

    "prod-config" {
        Invoke-Step "Validating docker-compose.yml" {
            docker compose -f docker-compose.yml config --quiet
        }
        if (Test-Path ".env.production") {
            Invoke-Step "Validating docker-compose.prod.yml" {
                docker compose -f docker-compose.prod.yml config --quiet
            }
        } else {
            Write-Host "Skipping docker-compose.prod.yml (.env.production not present locally)." -ForegroundColor Yellow
        }
        Write-Host "Compose configs valid." -ForegroundColor Green
    }

    "clean" {
        Write-Host "==> Cleaning Python caches and test containers" -ForegroundColor Cyan
        Get-ChildItem -Recurse -Directory -Include "__pycache__", ".pytest_cache", ".ruff_cache" -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -notmatch "\\\.venv\\" } |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item ".coverage" -Force -ErrorAction SilentlyContinue
        docker compose rm -f -s test db_test 2>$null | Out-Null
        Write-Host "Clean complete." -ForegroundColor Green
    }

    "status" {
        git status -sb
        git log -n 5 --oneline
    }

    "tags" {
        git tag -l --sort=-v:refname
    }

    "commit-draft" {
        & $Py scripts/generate_commit_msg.py
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to draft commit message."
        }
    }

    "commit-auto" {
        $tmpMsg = [System.IO.Path]::GetTempFileName()
        try {
            & $Py scripts/generate_commit_msg.py --staged-only | Out-File -FilePath $tmpMsg -Encoding utf8
            if ($LASTEXITCODE -ne 0) {
                throw "No staged changes found. Run 'git add ...' first."
            }
            Write-Host "==> Generated commit message:" -ForegroundColor Cyan
            Get-Content $tmpMsg
            git commit -F $tmpMsg
            if ($LASTEXITCODE -ne 0) {
                throw "git commit failed."
            }
        } finally {
            Remove-Item $tmpMsg -Force -ErrorAction SilentlyContinue
        }
    }

    "install-commit-hook" {
        $hookPath = Join-Path $RepoRoot ".git\hooks\prepare-commit-msg"
        $hookBody = @'
#!/bin/sh
MSG_FILE="$1"
COMMIT_SOURCE="$2"
if [ -x ".venv/Scripts/python.exe" ]; then
  PY=".venv/Scripts/python.exe"
elif [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="python3"
else
  PY="python"
fi
"$PY" scripts/generate_commit_msg.py --hook "$MSG_FILE" --source "$COMMIT_SOURCE"
'@
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($hookPath, ($hookBody -replace "`r`n", "`n"), $utf8NoBom)
        Write-Host "Installed Git prepare-commit-msg hook at $hookPath" -ForegroundColor Green
    }

    "push" {
        $branch = (git rev-parse --abbrev-ref HEAD).Trim()
        $gitExe = "C:\Program Files\Git\cmd\git.exe"
        if (-not (Test-Path $gitExe)) {
            $gitExe = "C:\Users\ACER\AppData\Local\Programs\Git\cmd\git.exe"
        }
        if (-not (Test-Path $gitExe)) { $gitExe = "git" }
        Invoke-Step "Pushing $branch to origin" {
            & $gitExe push -u origin $branch
        }
    }

    default {
        Write-Error "Unknown task '$Task'. Run '.\dev.ps1 help' to see available tasks."
        exit 1
    }
}
