# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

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

### Running the App

```bash
# Activate venv + start on port 18001
source .venv/bin/activate
python -m uvicorn app:app --host 0.0.0.0 --port 18001 --log-level warning
```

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
  assets/legacy/            Bundled CSS from legacy SSR pages
```

### Key Patterns

- **Envelope response**: All backend JSON APIs return `{success, data, error, timestamp, trace_id}`. `ApiClient` auto-unwraps this — feature api.ts files don't need manual unwrap.
- **SPA history mode**: Backend serves SPA HTML for any 404 with `Accept: text/html` on non-API paths (`bootstrap/http_errors.py`).
- **Legacy CSS**: Each feature page imports its own `*.bundle.css` from `assets/legacy/` — these are compiled from the original SSR page styles.
- **Accent theming**: 6-color palette rotates every 15s on dashboard. CSS vars: `--accent`, `--accent2`, `--accent-glow`. Applied via `applyAccentVars()` in `design/tokens.ts`.

### Backend API Prefix Convention

| Feature | API prefix | Router file |
|---------|-----------|-------------|
| Config | `/admin/api/config/` | `admin/routes_config.py` |
| Dashboard | `/admin/api/dashboard/` | `admin/routes_dashboard_api.py` |
| Hotlist | `/admin/api/hotlist/` | `admin/routes_hotlist.py` |
| Dedup | `/admin/api/dedup/` | `admin/routes_dedup_api.py` |
| Crawler | `/admin/crawler/api/` | `admin/routes_crawler_api.py` (note: different prefix!) |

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
