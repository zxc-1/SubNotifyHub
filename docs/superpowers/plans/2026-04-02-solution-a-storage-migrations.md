# Solution A Storage Migrations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `tg_bot/storage/schema.py` 里堆成一锅的 migration 常量和函数拆成 registry + 分域模块，让 `schema.py` 回退为聚合入口。

**Architecture:** 本计划只处理 storage migration 域。`PR-A11` 先建 registry 骨架，`PR-A12` 拆 `share_map / offline`，`PR-A13` 拆 `hotlist / failed_updates` 并收薄 `schema.py`。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, SQLite, pytest, migration regression tests
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `tg_bot/storage/schema.py`
- Create: `tg_bot/storage/migrations/__init__.py`
- Create: `tg_bot/storage/migrations/share_map.py`
- Create: `tg_bot/storage/migrations/offline.py`
- Create: `tg_bot/storage/migrations/hotlist.py`
- Create: `tg_bot/storage/migrations/failed_updates.py`
- Create: `tests/unit/test_storage_migration_registry.py`

### Task 1: PR-A11 建立 registry skeleton

**Files:**
- Modify: `tg_bot/storage/schema.py`
- Create: `tg_bot/storage/migrations/__init__.py`
- Create: `tests/unit/test_storage_migration_registry.py`

- [ ] **Step 1: 写失败测试，锁定 migration registry 暴露域键**

```python
from tg_bot.storage.migrations import MIGRATION_REGISTRY


def test_storage_migration_registry_has_domain_keys() -> None:
    assert set(MIGRATION_REGISTRY) >= {"share_map", "offline", "hotlist", "failed_updates"}
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# tg_bot/storage/migrations/__init__.py
from __future__ import annotations

from collections.abc import Callable
from typing import Any

MigrationFn = Callable[[Any], None]

MIGRATION_REGISTRY: dict[str, tuple[MigrationFn, ...]] = {
    "share_map": (),
    "offline": (),
    "hotlist": (),
    "failed_updates": (),
}
```

`schema.py` 里只先引入 registry，不要在这一 task 就拆具体 SQL。

- [ ] **Step 4: 复跑 registry skeleton 测试**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tests/unit/test_storage_migration_registry.py
git commit -m "refactor: bootstrap tg storage migration registry"
```

### Task 2: PR-A12 抽出 share_map migrations

**Files:**
- Modify: `tg_bot/storage/schema.py`
- Create: `tg_bot/storage/migrations/share_map.py`
- Modify: `tests/unit/test_storage_migration_registry.py`

- [ ] **Step 1: 写失败测试，锁定 share_map 域不再留在 `schema.py`**

```python
from pathlib import Path


def test_schema_module_imports_share_map_migrations() -> None:
    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.share_map import" in text
    assert "SHARE_MAP_COLUMN_MIGRATIONS" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# tg_bot/storage/migrations/share_map.py
from __future__ import annotations

SHARE_MAP_COLUMN_MIGRATIONS = (
    ("ALTER TABLE share_tmdb_map ADD COLUMN season INTEGER", "season"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN strength TEXT", "strength"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN confidence REAL", "confidence"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_title TEXT", "evidence_title"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_year INTEGER", "evidence_year"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN file_sig TEXT", "file_sig"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN content_hash TEXT", "content_hash"),
)


def ensure_share_map_columns(conn) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(share_tmdb_map)").fetchall()}
    for statement, column in SHARE_MAP_COLUMN_MIGRATIONS:
        if column in cols:
            continue
        conn.execute(statement)
```

同步把 `SHARE_TMDB_MAP_V2_*`、`SHARE_CONTENT_HASH_BACKFILL_*` 和 `_backfill_share_content_hash(...)` / `_rebuild_share_tmdb_map_if_needed(...)` 收到 `share_map.py`。

- [ ] **Step 4: 复跑 share_map 相关回归**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py tests/unit/test_storage_schema_pr5.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/storage/schema.py tg_bot/storage/migrations/share_map.py tests/unit/test_storage_migration_registry.py
git commit -m "refactor: extract share-map migrations"
```

### Task 3: PR-A12 抽出 offline migrations

**Files:**
- Modify: `tg_bot/storage/schema.py`
- Create: `tg_bot/storage/migrations/offline.py`
- Modify: `tests/unit/test_storage_migration_registry.py`

- [ ] **Step 1: 写失败测试，锁定 offline 迁移 owner 已切到子模块**

```python
from pathlib import Path


def test_schema_module_imports_offline_migrations() -> None:
    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.offline import" in text
    assert "def _migrate_offline_seen_columns" not in text
    assert "def _migrate_pending_offline_dup_columns" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_storage_schema_pr5.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# tg_bot/storage/migrations/offline.py
from __future__ import annotations

import time


def migrate_offline_seen_columns(conn) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(offline_seen)").fetchall()}
    if "first_ts" not in cols:
        conn.execute("ALTER TABLE offline_seen ADD COLUMN first_ts REAL")
    if "last_ts" not in cols:
        conn.execute("ALTER TABLE offline_seen ADD COLUMN last_ts REAL")


def migrate_pending_offline_dup_columns(conn) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(pending_offline_dup)").fetchall()}
    if "k" not in cols:
        conn.execute("ALTER TABLE pending_offline_dup ADD COLUMN k TEXT")
    if "wp_path_id" not in cols:
        conn.execute("ALTER TABLE pending_offline_dup ADD COLUMN wp_path_id INTEGER")
```

把 `time.time()` 回填和 warn/detail 文案一并迁过去，`schema.py` 只保留调用入口。

- [ ] **Step 4: 复跑 offline 相关回归**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_storage_schema_pr5.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/storage/schema.py tg_bot/storage/migrations/offline.py tests/unit/test_storage_migration_registry.py
git commit -m "refactor: extract offline migrations"
```

### Task 4: PR-A13 抽出 hotlist migration

**Files:**
- Modify: `tg_bot/storage/schema.py`
- Create: `tg_bot/storage/migrations/hotlist.py`
- Modify: `tests/unit/test_storage_migration_registry.py`

- [ ] **Step 1: 写失败测试，锁定 hotlist backfill 不再留在 `schema.py`**

```python
from pathlib import Path


def test_schema_module_imports_hotlist_migrations() -> None:
    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.hotlist import" in text
    assert "HOTLIST_AUTO_STATE_BACKFILL" not in text
    assert "def _migrate_hotlist_auto_state" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_webhook_outbox_shadow_migration.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# tg_bot/storage/migrations/hotlist.py
from __future__ import annotations

HOTLIST_AUTO_STATE_BACKFILL = """
INSERT OR IGNORE INTO douban_hotlist_auto_state_v2(
    list_key, subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts
)
SELECT list_key, subject_id, '', last_try_ts, attempt_count, last_ok, last_reason, NULL
FROM douban_hotlist_auto_state
"""


def migrate_hotlist_auto_state(conn) -> None:
    row = conn.execute("SELECT COUNT(1) FROM douban_hotlist_auto_state_v2").fetchone()
    v2_count = int(row[0] or 0) if row else 0
    if v2_count == 0:
        conn.execute(HOTLIST_AUTO_STATE_BACKFILL)
```

- [ ] **Step 4: 复跑 hotlist 相关回归**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_webhook_outbox_shadow_migration.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/storage/schema.py tg_bot/storage/migrations/hotlist.py tests/unit/test_storage_migration_registry.py
git commit -m "refactor: extract hotlist migrations"
```

### Task 5: PR-A13 抽出 failed_updates migration

**Files:**
- Modify: `tg_bot/storage/schema.py`
- Create: `tg_bot/storage/migrations/failed_updates.py`
- Modify: `tests/unit/test_storage_migration_registry.py`

- [ ] **Step 1: 写失败测试，锁定 failed_update migration owner 已切到子模块**

```python
from pathlib import Path


def test_schema_module_imports_failed_update_migrations() -> None:
    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.failed_updates import" in text
    assert "def _migrate_failed_update_columns" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_webhook_outbox_shadow_migration.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# tg_bot/storage/migrations/failed_updates.py
from __future__ import annotations


def migrate_failed_update_columns(conn) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(failed_update)").fetchall()}
    if "trace" not in cols:
        conn.execute("ALTER TABLE failed_update ADD COLUMN trace TEXT")
```

保留现有 `biz.warn_once(...)` 文案，不要改 warning key / 文本级别。

- [ ] **Step 4: 复跑 failed_update 相关回归**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_webhook_outbox_shadow_migration.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/storage/schema.py tg_bot/storage/migrations/failed_updates.py tests/unit/test_storage_migration_registry.py
git commit -m "refactor: extract failed-update migrations"
```

### Task 6: PR-A13 薄化 `schema.py` 聚合入口

**Files:**
- Modify: `tg_bot/storage/schema.py`
- Modify: `tests/unit/test_storage_migration_registry.py`

- [ ] **Step 1: 写失败测试，锁定 `schema.py` 只保留 registry 调用**

```python
from pathlib import Path


def test_schema_module_only_wires_migration_registry() -> None:
    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "ensure_migration_markers" in text
    assert "for migration_group in MIGRATION_REGISTRY.values()" in text
    assert "for migration in migration_group" in text
```

- [ ] **Step 2: 跑定向测试确认 `schema.py` 仍然过胖**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
from tg_bot.storage.migrations import MIGRATION_REGISTRY


def ensure_migration_markers(conn: sqlite3.Connection) -> None:
    for migration_group in MIGRATION_REGISTRY.values():
        for migration in migration_group:
            migration(conn)
```

`schema.py` 最终只保留 core table/index 建表逻辑、registry 调用和连接初始化入口。

- [ ] **Step 4: 复跑 storage 全链回归**

Run: `python3 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_storage_schema_pr5.py tests/unit/test_share_map_compatibility_observability_prc.py tests/unit/test_webhook_outbox_shadow_migration.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/storage/schema.py tests/unit/test_storage_migration_registry.py
git commit -m "refactor: thin tg storage schema migration entrypoint"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版一次 task 同时拆 `share_map / offline` 或 `hotlist / failed_updates`，颗粒度仍然过粗。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置、Task 6 wiring 断言与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。
