# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Git Workflow (MANDATORY)

### Branch Strategy

**CRITICAL RULE: Never commit or push directly to `main` or `master` unless explicitly instructed.**

Before any `git commit`:
1. Check current branch: `git branch --show-current`
2. If on `main`/`master`, create feature branch first:
   ```bash
   git checkout -b fix/descriptive-name
   # or
   git checkout -b feat/descriptive-name
   ```

### Standard Workflow

```bash
# 1. Create feature branch from main
git checkout main
git pull origin main
git checkout -b fix/issue-description

# 2. Make changes and commit
git add <files>
git commit -m "type(scope): description"

# 3. Push to remote (first time use -u)
git push -u origin fix/issue-description

# 4. Create PR
gh pr create --title "fix: concise title (<70 chars)" \
  --body "## Changes\n- \n\n## Testing\n- \n\n## Notes\n- "

# 5. Wait for CI to pass (green checkmarks)

# 6. Merge PR (via GitHub UI or CLI)
gh pr merge --squash  # or --merge or --rebase

# 7. After merge, delete feature branch
git checkout main
git pull origin main
git branch -d fix/issue-description
```

### After Squash Merge: Never Reuse the Branch (CRITICAL)

Default merge method here is **squash** (see #246/#244/#242/#241). Squash creates a
**brand-new single commit** on `main` with a different SHA than the branch's original
commits. Git never treats the squashed commit as equal to those originals, so the
branch's commits stay "unmerged" forever in git's view.

**Rule: once a PR is squash-merged, abandon that branch. Never add commits to it and
open a second PR.** Doing so drags every already-merged commit back into the new PR's
diff → guaranteed conflict against `main` (this caused the #247 mess).

```bash
# After a PR is squash-merged, ALWAYS start the next work from a fresh branch:
git checkout main && git pull origin main
git branch -D fix/old-merged-branch      # delete the merged branch
git checkout -b feat/next-thing          # new work = new branch off latest main
```

Before opening any PR, verify the branch isn't sitting on top of an already-merged
(squashed) branch: `git log --oneline origin/main..HEAD` should show ONLY the commits
you intend to ship. If it lists commits whose work is already in `main`, rebase them
off first: `git rebase --onto origin/main <last-already-merged-sha>`.

### Exception: Direct Push to Main

Only when user explicitly says:
- "直接推 main" / "push to main directly"
- "skip PR" / "no PR needed"
- "hotfix to main"

Otherwise, **always** use feature branch + PR workflow.

### Pre-commit Execution Check

Before running `git commit`, always verify:
```bash
current_branch=$(git branch --show-current)
if [ "$current_branch" = "main" ] || [ "$current_branch" = "master" ]; then
    echo "❌ ERROR: Cannot commit directly to main/master"
    echo "Create feature branch first: git checkout -b fix/description"
    exit 1
fi
```

## Commands

### Python Backend (run from repo root)

```bash
# Targeted test (preferred)
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>

# Lint
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache .

# Format check
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache .

# Full PR gate (lint + unit-fast + contract + integration)
npm run pr:gate

# Test + auto-cleanup
npm run test:clean -- <target>

# Clean transient caches
npm run clean
```

### Frontend (run from `frontend/`)

```bash
pnpm build          # typecheck (vue-tsc) + vite build
pnpm dev            # dev server
pnpm typecheck      # vue-tsc --noEmit only
pnpm lint           # eslint (--max-warnings 0)
pnpm test:unit      # vitest
pnpm test:e2e       # playwright
```

**Before running e2e locally**: kill any stale preview/vite process on ports 4173/5173 first
(`lsof -ti :4173 :5173 | xargs kill 2>/dev/null`). A leftover preview server serves a **stale
build**, so Playwright reuses it and asserts against outdated code — producing false failures
that don't reproduce in CI (CI always spins up a fresh webServer).

### Running the App

```bash
# Dev backend on port 18001 (hot reload); data lives in $HOME/.subnotifyhub/dev-data
npm run start:dev
```

Anything run from the repo checkout without `DATA_FALLBACK_ROOT` (hand-started uvicorn, `tools/cli.py`, `scripts/*`) uses the same `$HOME/.subnotifyhub/dev-data`; only images without `.git` keep the old `/tmp/emby_notifier_data` default, which macOS wipes (dev DB and `.env` were lost once).

## Work Flow Routing

- **Q (Quick)**: Single-file fix, small config, typo, comment, local test → `Discover -> Execute -> Verify`
- **S (Standard)**: Multi-file bugfix, medium feature, local refactor, test enhancement → `Discover -> Plan -> Execute -> Verify`
- **C (Complex)**: Cross-module feature, shared contract, config system, core flow change → Add design doc before execution
- **R (Review)**: User explicitly requests review → `Discover -> Verify`, findings and risks first, conclusion last

## Stage Requirements

- **Discover**: Read relevant implementation, config, tests, docs first; query minimal external sources when needed
- **Plan**: Clarify which files to change, why, and how to verify; complex tasks write to `docs/superpowers/`
- **Execute**: Small incremental changes, verify locally; return to Plan if scope expands
- **Verify**: Default order: targeted `pytest` → `ruff check` → `npm run clean` → broader regression; state what wasn't verified

## Architecture

### Backend (Python 3.12, FastAPI/Starlette)

Entry: `app.py` → `core.bootstrap.create_app()` → `bootstrap/bootstrap_app_factory.py`

```
bootstrap/          App factory, lifespan, preflight checks, wiring, error handlers
admin/              Admin UI routes (HTML pages + JSON API endpoints)
  routes.py         Router aggregator (includes all sub-routers)
  _spa_html.py      Vue 3 SPA HTML renderer (reads Vite manifest, injects app_config)
  routes_*_api.py   JSON API endpoints per feature
  routes_*.py       HTML page routes (serve SPA entry for client-side routing)
api/                Public API layer
application/        Use cases / application services
domain/             Domain models
services/           Service layer (dedup, crawler, runtime, etc.)
core/               Infrastructure (DB, cache, middleware, logging, plugins, admin_auth)
settings/           Configuration system
crawler/            Crawler subsystem
notifier/           Notification dispatch
tg_bot/             Telegram bot
integrations/       External service integrations
```

### Frontend (Vue 3 + TypeScript + Vite + Pinia)

Located in `frontend/`. Builds to `frontend/dist/` which the backend serves as static assets.

```
frontend/src/
  main.ts                   App bootstrap (provide ApiClient, mount router)
  App.vue                   Root: TopBar + router-view + CmdPalette + Toast
  api/client.ts             ApiClient with auto envelope unwrap ({success,data,error})
  design/tokens.ts          Accent palette, CSS var application
  stores/app.ts             Global state (theme, accent, sync, user)
  features/
    auth/                   Login/password pages
    dashboard/              Homepage (hero, charts, services, recent)
    hotlist/                Subscription management (3 tabs: MySubs, Builtins, Defaults)
    config/                 Service configuration (8 services, rail + workspace)
    dedup/                  Media dedup (3 tabs: Duplicates, Monitor, Settings)
    crawler/                NSFW crawler (2 tabs: Wall, Tasks)
  components/               Shared (TopBar, CmdPalette, Toast, Confirm)
  composables/              Shared hooks (useApi, useTheme, useCmdPalette)
  styles/                   Shared SPA shell and page-level CSS
```

### Key Patterns

- **Envelope response**: All backend JSON APIs return `{success, data, error, timestamp, trace_id}`. `ApiClient` auto-unwraps this — feature api.ts files don't need manual unwrap.
- **SPA history mode**: Backend serves SPA HTML for any 404 with `Accept: text/html` on non-API paths (`bootstrap/http_errors.py`).
- **SPA CSS**: Shared shell styles live in `src/styles/`; feature pages import their scoped page CSS directly from `src/features/*/`.
- **Accent theming**: 6-color palette rotates every 15s on dashboard. CSS vars: `--accent`, `--accent2`, `--accent-glow`. Applied via `applyAccentVars()` in `design/tokens.ts`.

### Backend API Prefix Convention

| Feature | API prefix | Router file |
|---------|-----------|-------------|
| Config | `/admin/api/config/` | `admin/routes_config.py` |
| Dashboard | `/admin/api/dashboard/` | `admin/routes_dashboard_api.py` |
| Hotlist | `/admin/api/hotlist/` | `admin/routes_hotlist.py` |
| Dedup | `/admin/api/dedup/` | `admin/routes_dedup_api.py` |
| Crawler | `/admin/crawler/api/` | `admin/routes_crawler_api.py` (note: different prefix!) |

## Project Map

- Crawler pipeline: `crawler/`, `services/crawler/`, `tests/unit/crawler/`
- Notification & bot: `notifier/`, `tg_bot/`, `tests/unit/`
- Use cases & domain: `application/`, `domain/`, `services/`
- Infrastructure & integration: `core/`, `settings/`, `integrations/`
- Documentation & design: `docs/`, `docs/superpowers/`

## Path-Level Rules

- `services/`, `application/`, `domain/`: Feature fixes must include minimal reproducible test or explain blocker
- `crawler/`, `services/crawler/`: Prioritize targeted regression in `tests/unit/crawler/`
- `notifier/`, `tg_bot/`: Must consider message side effects, idempotency, retry, and user-visible behavior
- `core/`, `settings/`, `integrations/`: Check upstream/downstream before changes; expand verification scope when needed
- `tests/`: Allow adding/adjusting tests to reflect correct behavior; never weaken assertions to pass tests
- Tests verify behavior and edge cases first; mock only for external side effects, time, network, expensive deps — never mock core logic under test
- Config files: only change fields directly related to task; avoid incidental reordering

## High-Risk Areas

- **High-risk directories**: `core/db/`, `core/middleware/`, `settings/`, `services/runtime/`, `integrations/`
- **High-risk business**: Subscription state, notification dispatch, payment, permissions, user data, scheduling, DB migration, production config, default deployment, CI gates
- When touching high-risk areas: explain impact scope first; confirm before production or data writes
- `pyrightconfig.json`: only keep official Pyright fields; don't add internal runner fields like `scope_only`
- When adding dependencies, deleting tracked files, adjusting test contracts, or removing historical assets: update related tests and doc references

## Do Not Touch

- Default no-modify: `.venv/`, `.pytest_cache/`, `.ruff_cache/`, `.tmp/`, `.tmp_e2e/`, `__pycache__/`
- Default no-modify: `.windsurf/`, local IDE config, personal credentials, environment secrets (unless explicitly requested)
- Don't rollback user's existing changes; explain conflicts first
- Cleanup only deletes caches and explicitly authorized redundant files; don't remove "messy-looking" convention config files

## Pre-commit Constraints

- **Modularity**: `MAX_FUNC_LINES=160`, `MAX_COMPLEXITY=12` (enforced on staged Python files)
- **No swallowed exceptions**: bare `except: pass` or empty handlers are flagged
- **Human-readable logs**: log messages must be descriptive
- **Layering**: enforced dependency direction between layers
- Bypass with `--no-verify` only when pre-existing technical debt blocks commit (document in message)

## Key Constraints

- Python 3.12 target, ruff line-length 160
- Frontend: pnpm (not npm/yarn), Vue 3 Composition API + `<script setup>`
- Pydantic models use `extra="forbid"` (`_StrictData` pattern)
- Admin auth: credentials stored at path from `ADMIN_PASSWORD_FILE` setting; initial password written to `.admin_init_password`
- Docker: single container, port 8000 internal, SQLite storage at `/data/`

## Subagent & Parallelism

- Distinguish blocking main-line tasks from parallelizable side tasks; blocking tasks handled by main agent directly
- Read-only research can parallelize; write tasks default to serial
- Two write tasks must not modify same file; same hotspot directory or same core abstraction also prefer serial
- Default max 3 subtasks per round, write tasks usually ≤2
- When dispatching subtasks, specify: goal, allowed scope, forbidden areas, expected output, suggested verification, stop condition

## Documentation Standards

- Cross-module features or architecture changes: add `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md`
- Complex tasks with >2 implementation steps: add `docs/superpowers/plans/YYYY-MM-DD-<topic>.md`
- Small fixes, small config, single-file typo, local test additions: no design doc required

## Delivery Standards

- Fix tasks must state: changed files, verification command, verification result, remaining risks
- Review tasks list findings by severity, include file location and reproducible evidence
- If verification fails or cannot verify: give real status, failure reason, next-step suggestion
- Before commit, suggest running: `git status --short`, `git diff --check`, confirm no new cache directories generated

## Rule Maintenance

- Only update this file when: same reminder repeats, code review points out omission, or project convention changes
- Each update: prioritize deleting outdated content, then add one-line new rule; avoid rules that only grow
- When updating rules, verify commands still exist in `package.json`, `pyproject.toml`, scripts, or test config; don't leave dead commands
- **Suitable for this file**: commands, boundaries, path risks, verification standards, project-specific gotchas
- **Not suitable for this file**: complete API docs, chat style, historical changelog, one-time operation steps
