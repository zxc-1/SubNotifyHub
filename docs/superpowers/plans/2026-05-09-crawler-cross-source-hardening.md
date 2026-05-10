# Crawler Cross-Source Hardening Final Record

**Date:** 2026-05-09 plan, 2026-05-10 verification/follow-up  
**Scope:** crawler runtime, admin crawler BFF/UI, SQLite schema migration, article identity, detail trace, x1080x/sehuatang/t66y plugin hardening.  
**Original goal:** 根治 `/Users/dala/Desktop/未命名文件夹/bug.md` 中 9 个采集任务问题，并把 x1080x 修复抽成跨源契约，覆盖 sehuatang 与 t66y。

> This file is now the final implementation and verification record. The older step-by-step implementation snippets were removed because they were superseded by review amendments and actual implementation, and keeping them created conflicting guidance for future agents.

## Outcome

当前自动化回归和代码复核结论：已完成一轮跨源根因治理，覆盖 UI 状态、任务分页、来源元数据、schema migration、文章身份、详情抓取证据、页面判定和三源插件 trace。  
仍未声明“完美根治”的边界：未做真实浏览器/UI replay；当前 worktree 尚未分批提交；多进程/多容器共享同一 SQLite 文件时，migration 仍建议另加进程间锁或部署侧串行化。

## Final implementation summary

### Task 1 — Unified task run view

- Added `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/run_view_service.py`.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/admin/routes_crawler_api.py` and `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/dashboard_service.py` now share the same run/health view semantics.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/static/admin_crawler/src/components/heroStatus.js`, `/Users/dala/Desktop/项目/0322/SubNotifyHub/static/admin_crawler/src/pages/tasks/table.js`, and `/Users/dala/Desktop/项目/0322/SubNotifyHub/static/admin_crawler/src/pages/tasks/dashboard.js` use `healthStatus` / `runStatus` instead of deriving current failure solely from `lastOk`.
- Regression coverage includes running-current/failed-previous status and frontend text contracts.

### Task 2 — Explicit source metadata and page limit

- Added `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/plugins/source_metadata.py`.
- `/meta` is a pure config/fallback metadata read path and does not instantiate plugins.
- Source-specific page limits are exposed through metadata:
  - `sehuatang`: supports page limit, max 200.
  - `x1080x`: supports page limit, max 200 as admin UI limit.
  - `t66y`: `supports_page_limit=False` until planner/plugin support is fully wired.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/templates/pages/admin_crawler.html` and `/Users/dala/Desktop/项目/0322/SubNotifyHub/static/admin_crawler/src/pages/tasks/modal.js` expose and submit `taskPageLimit` / `page_limit` from selected-source metadata.

### Task 3 — Idempotent schema migrations and startup safety

- Added `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/db/migrations.py`.
- Runtime startup paths call `run_crawler_migrations()` after base DDL:
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/runtime.py`
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/service.py`
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/runtime_bootstrap.py`
- Migration registry writes use duplicate-safe `INSERT OR IGNORE`.
- `crawler.detail_fetch_attempts` migration repairs partial/interrupted table state rather than relying only on `CREATE TABLE IF NOT EXISTS`.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/runtime_bootstrap.py` does not publish `request.app.state.crawler_db_pool` unless DDL and migrations succeed.
- Task 3 follow-up hardening on 2026-05-10: runtime bootstrap now serializes concurrent app-level cold starts with `_crawler_db_pool_init_lock`; regression proves concurrent `get_pool()` creates/runs DDL/migration once and reuses the published pool.

### Task 4 — Canonical article identity

- Added `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/article_identity.py`.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/item_upsert.py` now writes/uses source tid and canonical detail identity.
- `magnet_hash` remains persisted as metadata, but is not a generic same-source identity fallback.
- Same source + same magnet + different detail rows remain distinct.
- Legacy x1080x `archiver=1` detail URLs are preserved when matching old rows by `tid = source_tid * 10000`; canonical/legacy identity is stored in `article_meta.raw`.

### Task 5 — Shared detail trace persistence

- Added `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/detail_trace.py`.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/job_prepare_flow.py` initializes a shared `DetailTraceCollector` for detail jobs.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/job_finalize_flow.py` persists trace attempts on success and failure.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/run_job.py` preserves partially fetched `Item` raw data when later persistence fails.
- Trace persistence is best-effort: trace persistence failures are suppressed to avoid breaking the main crawler path.

### Task 6 — Page detector hardening

- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/utils/page_signals.py` now contains reusable x1080x/t66y structural positive-signal helpers.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/web_access/detectors.py` uses source-specific positive content gates before weak login noise.
- x1080x success requires structural content such as magnet, real detail DOM, or list DOM; plain `archiver=1`, `viewthread`, or Discuz boilerplate is not enough.

### Task 7 — Cross-source plugin instrumentation

- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/plugins/x1080x.py` records archive/detail attempts.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/plugins/sehuatang.py` records detail assessment attempts with assessment-derived `success`, `blocker`, and `page_state`.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/plugins/t66y.py` records detail, rmdown page, and rmdown magnet attempts; discover emits detail candidates without pre-resolving rmdown magnet.

### Task 8 — Regression matrix

- Regression coverage was added across BFF, frontend contracts, migration/schema contracts, identity/upsert, trace persistence, plugin fetch chains, and web access detectors.
- No new script was introduced; verification uses direct pytest/ruff/node/npm commands.

## Verification record

Commands run on 2026-05-10:

```bash
cd /Users/dala/Desktop/项目/0322/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_admin_crawler_api.py tests/unit/crawler/test_crawler_db_migrations.py tests/unit/crawler/test_sqlite_v2_schema_contract.py tests/unit/crawler/test_article_identity.py tests/unit/crawler/test_item_upsert_sqlite_v2.py tests/unit/crawler/test_detail_trace_persistence.py tests/unit/crawler/test_x1080x_fetch_chain.py tests/unit/crawler/test_x1080x_archiver_parse.py tests/unit/crawler/test_sehuatang_fetch_chain_logging.py tests/unit/crawler/test_sehuatang_detail_parse.py tests/unit/crawler/test_t66y_rmdown_fallback.py tests/unit/web_access/test_detectors.py tests/contract/test_frontend_template_js_contracts.py
cd /Users/dala/Desktop/项目/0322/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_view_service.py tests/unit/crawler/test_source_metadata.py tests/unit/crawler/test_plan_store_keywords.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/unit/test_crawler_usecases_pr3.py
cd /Users/dala/Desktop/项目/0322/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/crawler/run_view_service.py crawler/plugins/source_metadata.py crawler/db/migrations.py crawler/pipeline/article_identity.py crawler/pipeline/detail_trace.py admin/routes_crawler_api.py services/crawler/dashboard_service.py services/crawler/query_service.py crawler/runtime.py services/crawler/runtime_bootstrap.py crawler/pipeline/item_upsert.py crawler/pipeline/run_job.py crawler/pipeline/job_prepare_flow.py crawler/pipeline/job_finalize_flow.py crawler/plugins/x1080x.py crawler/plugins/sehuatang.py crawler/plugins/t66y.py crawler/utils/page_signals.py web_access/detectors.py tests/integration/test_admin_crawler_api.py tests/unit/crawler/test_crawler_db_migrations.py tests/unit/crawler/test_article_identity.py tests/unit/crawler/test_detail_trace_persistence.py tests/unit/crawler/test_item_upsert_sqlite_v2.py tests/unit/crawler/test_x1080x_fetch_chain.py tests/unit/crawler/test_sehuatang_fetch_chain_logging.py tests/unit/crawler/test_t66y_rmdown_fallback.py tests/unit/web_access/test_detectors.py tests/unit/crawler/test_run_view_service.py tests/unit/crawler/test_source_metadata.py tests/unit/crawler/test_plan_store_keywords.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/unit/test_crawler_usecases_pr3.py
cd /Users/dala/Desktop/项目/0322/SubNotifyHub && node --check static/admin_crawler/src/pages/tasks/modal.js && node --check static/admin_crawler/src/pages/tasks/table.js && node --check static/admin_crawler/src/pages/tasks/dashboard.js
cd /Users/dala/Desktop/项目/0322/SubNotifyHub && npm run clean
cd /Users/dala/Desktop/项目/0322/SubNotifyHub && git diff --check && git status --short
```

Observed results in this session:

- Main pytest matrix: 87 passed.
- Supplementary pytest matrix: 57 passed.
- Ruff: `All checks passed!`.
- JS syntax checks: exit 0.
- `npm run clean`: `[OK] transients is clean`.
- `git diff --check`: exit 0.

## Remaining boundaries and recommended follow-ups

- Real browser/UI replay of the original `x1080x 两页测试` against a live dev session has not been executed in this record.
- The changes are still unstaged/uncommitted in the current worktree.
- If deployment can run multiple processes or containers against the same SQLite file, add an inter-process migration lock or deploy-time serialized migration step; the current app-level lock protects concurrent cold starts inside one app instance.
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/data/crawler/covers/` remains an untracked runtime artifact and was intentionally not deleted.

## Rollback notes

- Schema additions are additive: `crawler.schema_migrations` and `crawler.detail_fetch_attempts` can remain unused if rollback is needed.
- Article identity changes affect upsert behavior; if rolling back after test runs, export affected rows first, then revert identity/upsert changes and rerun `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/crawler/test_item_upsert_sqlite_v2.py`.
- UI/BFF changes can be reverted independently from migration/identity/trace changes, but regression tests should be rerun for any partial rollback.
