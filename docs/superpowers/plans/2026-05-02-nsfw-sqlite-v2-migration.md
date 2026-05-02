# NSFW SQLite V2 Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 清空并重建 `public.db` / `crawler.db`，把 `nsfw.db.nsfw` 迁移为长期最优的 NSFW 内容主表结构。

**Architecture:** `public.db` 只存内容事实、扩展元数据和内容状态；`crawler.db` 只存采集/运行/投递/订阅状态。正式内容 ID 统一为 `article.id`，旧 `nsfw.tid` 保留为 `article.tid`。迁移采用“构建 `.next.db` -> 校验 -> 原子替换”流程，失败不改正式库。

**Tech Stack:** Python 3.12, SQLite, `sqlite3`, current `crawler.db.sqlite` ATTACH model, pytest, ruff.

---

## Summary

- 使用 `article.id INTEGER PRIMARY KEY AUTOINCREMENT` 作为内容内部主键。
- 保留旧 `nsfw.tid` 到 `article.tid`，只用于历史追溯、来源对账和来源去重。
- `public.db` 承载内容事实、元数据、内容状态、栏目目录和可选全文索引。
- `crawler.db` 承载采集计划、运行记录、队列、投递、订阅和断点状态。
- `crawler_items` 和 `crawler_offline_tasks` 不再重建，避免形成双主表和双投递队列。
- `nsfw.db` 只作为只读迁移源，迁移完成后业务代码不再读取它。

## File Structure

- Modify: `crawler/db/ddl_sqlite.sql`
  Owns the final SQLite schema for attached `public` and `crawler` databases.
- Create: `tools/migrate_nsfw_sqlite_v2.py`
  Owns dry-run/apply migration, backup, `.next.db` construction, validation, and atomic replacement.
- Modify: `crawler/pipeline/item_upsert.py`
  Writes crawler detail results into `public.article`, `public.article_meta`, and `public.article_flags` using `article.id`.
- Modify: `crawler/pipeline/job_persist_flow.py`
  Persists discovered rows with `article_id` and `source` names.
- Modify: `services/crawler/item_query_handlers.py`, `services/crawler/query_service.py`, `services/crawler/dashboard_service.py`, `services/crawler/delivery_handlers.py`, `services/crawler/item_handlers.py`, `services/crawler/run_handlers.py`
  Adapts admin and v2 BFF queries from legacy `tid/website/create_time/update_time` to `id/source/created_at/updated_at`.
- Modify: `crawler/subscriptions/store.py`, `crawler/subscriptions/scans.py`, `crawler/queue/delivery.py`, `crawler/delivery_notify.py`, `crawler/cover_cache.py`, `crawler/loop_terminal_flow.py`, `tg_bot/features/crawler/handlers.py`
  Adapts subscription, delivery, bot, and cover paths to `article.id`.
- Test: `tests/unit/crawler/test_sqlite_v2_schema_contract.py`, `tests/unit/crawler/test_nsfw_sqlite_migration.py`, existing crawler/admin integration tests.

## Target Schema

### `public.article`

```sql
CREATE TABLE IF NOT EXISTS public.article (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tid INTEGER,
  source TEXT NOT NULL,
  title TEXT NOT NULL,
  publish_date TEXT,
  magnet TEXT NOT NULL,
  magnet_hash TEXT,
  preview_images TEXT NOT NULL DEFAULT '[]',
  cover_url TEXT,
  detail_url TEXT,
  size INTEGER,
  section TEXT,
  category TEXT,
  sub_type TEXT,
  number TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### `public.article_meta`

```sql
CREATE TABLE IF NOT EXISTS public.article_meta (
  article_id INTEGER PRIMARY KEY REFERENCES article(id) ON DELETE CASCADE,
  raw TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### `public.article_flags`

```sql
CREATE TABLE IF NOT EXISTS public.article_flags (
  article_id INTEGER PRIMARY KEY REFERENCES article(id) ON DELETE CASCADE,
  emby INTEGER NOT NULL DEFAULT 0,
  favorite INTEGER NOT NULL DEFAULT 0,
  hidden INTEGER NOT NULL DEFAULT 0,
  manual_status TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### `public` indexes

```sql
CREATE UNIQUE INDEX IF NOT EXISTS public.uq_article_source_tid
  ON article(source, tid)
  WHERE tid IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS public.uq_article_detail_url
  ON article(detail_url)
  WHERE detail_url IS NOT NULL AND detail_url <> '';

CREATE INDEX IF NOT EXISTS public.idx_article_source_created
  ON article(source, created_at DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_section_created
  ON article(section, created_at DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_category_created
  ON article(category, created_at DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_magnet_hash
  ON article(magnet_hash)
  WHERE magnet_hash IS NOT NULL;

CREATE INDEX IF NOT EXISTS public.idx_article_publish_date
  ON article(publish_date DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_flags_emby
  ON article_flags(emby);
```

### `public.article_fts`

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS public.article_fts USING fts5(
  title,
  section,
  category,
  source,
  content='article',
  content_rowid='id',
  tokenize='unicode61'
);
```

The migration and DDL initialization must fail fast if FTS5 is unavailable. Do not silently continue with a degraded search table.

### `crawler.crawler_delivery_tasks`

```sql
CREATE TABLE IF NOT EXISTS crawler.crawler_delivery_tasks (
  id TEXT PRIMARY KEY,
  subscription_id TEXT REFERENCES crawler_subscriptions(id) ON DELETE SET NULL,
  scan_id TEXT REFERENCES crawler_subscription_scans(id) ON DELETE SET NULL,
  article_id INTEGER NOT NULL,
  deliver_to TEXT NOT NULL,
  magnet TEXT NOT NULL,
  save_path TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  run_after TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempt INTEGER NOT NULL DEFAULT 10,
  locked_at TEXT,
  lock_owner TEXT,
  last_error TEXT,
  meta TEXT NOT NULL DEFAULT '{}',
  remote_kind TEXT,
  remote_backend TEXT,
  remote_task_id TEXT,
  remote_status TEXT,
  remote_progress INTEGER,
  remote_error_code TEXT,
  remote_error_msg TEXT,
  result_paths TEXT,
  next_poll_at TEXT,
  poll_attempts INTEGER NOT NULL DEFAULT 0,
  last_polled_at TEXT,
  submitted_at TEXT,
  finished_at TEXT,
  notified_at TEXT,
  notify_success INTEGER,
  notify_failed INTEGER,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_delivery_article_target_path
  ON crawler_delivery_tasks(article_id, deliver_to, save_path);
```

### `crawler.discovered_items`

```sql
CREATE TABLE IF NOT EXISTS crawler.discovered_items (
  key TEXT PRIMARY KEY,
  detail_url TEXT,
  external_id TEXT,
  title TEXT NOT NULL,
  publish_date TEXT,
  source TEXT,
  section TEXT,
  category TEXT,
  preview_images TEXT,
  raw TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'discovered',
  last_error TEXT,
  article_id INTEGER,
  discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

Keep the existing plan/run/job/source/subscription tables, but update code references to the renamed article identity fields. Do not recreate `crawler_items` or `crawler_offline_tasks`.

## Migration Mapping

```text
nsfw.tid            -> article.tid
nsfw.website        -> article.source
nsfw.title          -> article.title
nsfw.publish_date   -> article.publish_date
nsfw.magnet         -> article.magnet
parsed btih hash    -> article.magnet_hash
nsfw.preview_images -> article.preview_images
nsfw.detail_url     -> article.detail_url
nsfw.size           -> article.size
nsfw.section        -> article.section
nsfw.category       -> article.category
nsfw.sub_type       -> article.sub_type
nsfw.number         -> article.number
nsfw.create_time    -> article.created_at and article.first_seen_at
nsfw.update_time    -> article.updated_at and article.last_seen_at
nsfw.emby           -> article_flags.emby
original row data   -> article_meta.raw
```

`article_meta.raw` must include at least:

```json
{
  "source_db": "nsfw.db",
  "legacy_tid": 123,
  "legacy_website": "sehuatang",
  "emby": 1
}
```

## Task 1: Add Schema Contract Tests

**Files:**
- Create: `tests/unit/crawler/test_sqlite_v2_schema_contract.py`
- Modify later: `crawler/db/ddl_sqlite.sql`

- [ ] **Step 1: Write the failing schema contract test**

Create `tests/unit/crawler/test_sqlite_v2_schema_contract.py`:

```python
from __future__ import annotations

import asyncio
from pathlib import Path

from crawler.db.sqlite import create_sqlite_pool, run_ddl


DDL = Path("crawler/db/ddl_sqlite.sql")


def _cols(rows: list[dict[str, object]]) -> set[str]:
    return {str(row["name"]) for row in rows}


def test_sqlite_v2_schema_contract(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)

        async with pool.pool.acquire() as conn:
            article_cols = _cols(await conn.fetch("PRAGMA public.table_info('article')"))
            assert {"id", "tid", "source", "created_at", "updated_at"}.issubset(article_cols)
            assert "website" not in article_cols
            assert "create_time" not in article_cols
            assert "update_time" not in article_cols

            meta_cols = _cols(await conn.fetch("PRAGMA public.table_info('article_meta')"))
            assert "article_id" in meta_cols
            assert "tid" not in meta_cols

            flags_cols = _cols(await conn.fetch("PRAGMA public.table_info('article_flags')"))
            assert {"article_id", "emby", "favorite", "hidden"}.issubset(flags_cols)

            delivery_cols = _cols(await conn.fetch("PRAGMA crawler.table_info('crawler_delivery_tasks')"))
            assert "article_id" in delivery_cols
            assert "item_id" not in delivery_cols

            discovered_cols = _cols(await conn.fetch("PRAGMA crawler.table_info('discovered_items')"))
            assert "article_id" in discovered_cols
            assert "tid" not in discovered_cols
            assert "source" in discovered_cols
            assert "website" not in discovered_cols

            tables = {
                str(row["name"])
                for row in await conn.fetch(
                    "SELECT name FROM crawler.sqlite_master WHERE type='table'"
                )
            }
            assert "crawler_items" not in tables
            assert "crawler_offline_tasks" not in tables

        await pool.close()

    asyncio.run(scenario())
```

- [ ] **Step 2: Run the schema contract test and confirm red**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_sqlite_v2_schema_contract.py
```

Expected: fails because current DDL still uses `tid` as primary key and `crawler_delivery_tasks.item_id`.

- [ ] **Step 3: Commit only after Task 2 turns the test green**

Commit is deferred to Task 2 because this task intentionally introduces a failing test.

## Task 2: Rewrite SQLite DDL

**Files:**
- Modify: `crawler/db/ddl_sqlite.sql`
- Test: `tests/unit/crawler/test_sqlite_v2_schema_contract.py`

- [ ] **Step 1: Replace DDL content**

Update `crawler/db/ddl_sqlite.sql` to define the target schema described in this plan:

- `public.article` uses `id` primary key and keeps `tid` as legacy field.
- `public.article_meta` references `article_id`.
- `public.article_flags` exists.
- `public.article_fts` exists and is maintained by triggers.
- `crawler.crawler_delivery_tasks` uses `article_id`.
- `crawler.discovered_items` uses `article_id` and `source`.
- `crawler_items` and `crawler_offline_tasks` are absent.

- [ ] **Step 2: Run schema contract test and confirm green**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_sqlite_v2_schema_contract.py
```

Expected: `1 passed`.

- [ ] **Step 3: Commit schema contract and DDL**

Run:

```bash
git add crawler/db/ddl_sqlite.sql tests/unit/crawler/test_sqlite_v2_schema_contract.py
git commit -m "refactor(crawler): 重建 NSFW SQLite 表结构"
```

## Task 3: Add Migration Tool Tests

**Files:**
- Create: `tests/unit/crawler/test_nsfw_sqlite_migration.py`
- Create later: `tools/migrate_nsfw_sqlite_v2.py`

- [ ] **Step 1: Write migration tests**

Create `tests/unit/crawler/test_nsfw_sqlite_migration.py`:

```python
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tools.migrate_nsfw_sqlite_v2 import migrate_nsfw_sqlite_v2


def _create_nsfw_db(path: Path, rows: list[tuple[object, ...]]) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE nsfw (
          tid INTEGER,
          number TEXT,
          title TEXT,
          publish_date TEXT,
          magnet TEXT,
          preview_images TEXT,
          detail_url TEXT,
          size INTEGER,
          section TEXT,
          category TEXT,
          website TEXT,
          create_time TEXT,
          update_time TEXT,
          sub_type TEXT,
          emby INTEGER
        )
        """
    )
    conn.executemany(
        """
        INSERT INTO nsfw (
          tid, number, title, publish_date, magnet, preview_images, detail_url,
          size, section, category, website, create_time, update_time, sub_type, emby
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        rows,
    )
    conn.commit()
    conn.close()


def test_migration_preserves_legacy_tid_and_generates_article_id(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    public = tmp_path / "public.db"
    crawler = tmp_path / "crawler.db"
    backup_dir = tmp_path / "backups"
    _create_nsfw_db(
        nsfw,
        [
            (
                100,
                "ABC-001",
                "Title A",
                "2026-01-01",
                "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "https://img/a.jpg",
                "https://example/a",
                1024,
                "Section",
                "Category",
                "sehuatang",
                "2026-01-02 03:04:05",
                "2026-01-03 03:04:05",
                "movie",
                1,
            ),
            (
                101,
                "ABC-002",
                "Title B",
                "2026-01-02",
                "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
                "[\"https://img/b.jpg\"]",
                "https://example/b",
                2048,
                "Section",
                "Category",
                "sehuatang",
                "2026-01-04 03:04:05",
                "2026-01-05 03:04:05",
                "movie",
                0,
            ),
        ],
    )

    report = migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=public,
        crawler_db=crawler,
        backup_dir=backup_dir,
        apply=True,
    )
    assert report.source_rows == 2
    assert report.article_rows == 2

    conn = sqlite3.connect(public)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, tid, source, title, magnet_hash FROM article ORDER BY id").fetchall()
    assert [row["id"] for row in rows] == [1, 2]
    assert [row["tid"] for row in rows] == [100, 101]
    assert rows[0]["source"] == "sehuatang"
    assert rows[0]["magnet_hash"] == "0123456789abcdef0123456789abcdef01234567"

    flags = conn.execute("SELECT article_id, emby FROM article_flags ORDER BY article_id").fetchall()
    assert [(row["article_id"], row["emby"]) for row in flags] == [(1, 1), (2, 0)]

    meta = conn.execute("SELECT raw FROM article_meta WHERE article_id=1").fetchone()["raw"]
    assert '"legacy_tid": 100' in meta
    assert '"legacy_website": "sehuatang"' in meta
    conn.close()


def test_migration_rejects_duplicate_detail_url(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    _create_nsfw_db(
        nsfw,
        [
            (1, "N1", "A", "2026-01-01", "magnet:a", "", "https://dup", 1, "S", "C", "sehuatang", "2026-01-01", "2026-01-01", "movie", 0),
            (2, "N2", "B", "2026-01-02", "magnet:b", "", "https://dup", 1, "S", "C", "sehuatang", "2026-01-02", "2026-01-02", "movie", 0),
        ],
    )

    with pytest.raises(ValueError, match="duplicate_detail_url"):
        migrate_nsfw_sqlite_v2(
            nsfw_db=nsfw,
            public_db=tmp_path / "public.db",
            crawler_db=tmp_path / "crawler.db",
            backup_dir=tmp_path / "backups",
            dry_run=True,
        )


def test_migration_allows_duplicate_source_magnet(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    _create_nsfw_db(
        nsfw,
        [
            (1, "N1", "A", "2026-01-01", "magnet:same", "", "https://a", 1, "S", "C", "sehuatang", "2026-01-01", "2026-01-01", "movie", 0),
            (2, "N2", "B", "2026-01-02", "magnet:same", "", "https://b", 1, "S", "C", "sehuatang", "2026-01-02", "2026-01-02", "movie", 0),
        ],
    )

    report = migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=tmp_path / "public.db",
        crawler_db=tmp_path / "crawler.db",
        backup_dir=tmp_path / "backups",
        dry_run=True,
    )
    assert report.source_rows == 2
    assert report.duplicate_source_magnet_groups == 1
```

- [ ] **Step 2: Run migration tests and confirm red**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_nsfw_sqlite_migration.py
```

Expected: fails because `tools.migrate_nsfw_sqlite_v2` does not exist yet.

## Task 4: Create Migration Tool

**Files:**
- Create: `tools/migrate_nsfw_sqlite_v2.py`
- Test: `tests/unit/crawler/test_nsfw_sqlite_migration.py`

- [ ] **Step 1: Implement migration module and CLI**

Create `tools/migrate_nsfw_sqlite_v2.py` with:

- `MigrationReport` dataclass.
- `migrate_nsfw_sqlite_v2(...)` function.
- `main()` CLI using `argparse`.
- `--dry-run` and `--apply` as mutually exclusive required modes.
- read-only connection to source `nsfw.db`.
- timestamped backups for `--apply`.
- `.next.db` construction and `os.replace` after validation.

Core behavior:

```python
@dataclass(slots=True)
class MigrationReport:
    source_rows: int
    article_rows: int
    article_meta_rows: int
    article_flags_rows: int
    duplicate_source_magnet_groups: int
    public_next_db: str
    crawler_next_db: str
    applied: bool
```

The implementation must:

- reject empty `title`, `magnet`, or `website`;
- reject duplicate non-empty `detail_url`;
- reject duplicate `(website, tid)` where `tid` is not null;
- allow duplicate `(website, magnet)` and report the duplicate group count;
- normalize `preview_images` to a JSON array string;
- extract 40-character BTIH hash into `magnet_hash`;
- insert all source rows into `article`;
- insert matching rows into `article_meta` and `article_flags`;
- populate `crawler_section` from distinct non-empty `(source, section)`.

- [ ] **Step 2: Run migration tests and confirm green**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_nsfw_sqlite_migration.py
```

Expected: all tests pass.

- [ ] **Step 3: Commit migration tests and tool**

Run:

```bash
git add tools/migrate_nsfw_sqlite_v2.py tests/unit/crawler/test_nsfw_sqlite_migration.py
git commit -m "feat(crawler): 增加 NSFW 数据迁移工具"
```

## Task 5: Update Crawler Write Path

**Files:**
- Modify: `crawler/pipeline/item_upsert.py`
- Modify: `crawler/pipeline/job_persist_flow.py`
- Test: `tests/unit/crawler/`

- [ ] **Step 1: Add or update tests for crawler writes**

Add tests that run `upsert_item(...)` against temp SQLite DB and assert:

- returned value equals `article.id`;
- `article.source` is populated from plugin source;
- `article.tid` remains null for newly crawled items;
- `article_meta.article_id` references `article.id`;
- `crawler_section.source` uses `article.source`.

- [ ] **Step 2: Run tests and confirm red**

Run the new focused test with:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler
```

Expected: fails on legacy column names.

- [ ] **Step 3: Update write path**

Change write SQL:

- `website` -> `source`;
- `create_time` -> `created_at`;
- `update_time` -> `updated_at`;
- insert `first_seen_at` and `last_seen_at`;
- `article_meta.tid` -> `article_meta.article_id`;
- `discovered_items.tid` -> `discovered_items.article_id`;
- return `article.id`.

- [ ] **Step 4: Run focused tests and confirm green**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler
```

Expected: relevant crawler write tests pass.

- [ ] **Step 5: Commit crawler write path**

Run:

```bash
git add crawler/pipeline tests/unit/crawler
git commit -m "refactor(crawler): 使用 article.id 作为采集内容主键"
```

## Task 6: Update Admin and BFF Read/Delivery Paths

**Files:**
- Modify: `services/crawler/item_query_handlers.py`
- Modify: `services/crawler/query_service.py`
- Modify: `services/crawler/dashboard_service.py`
- Modify: `services/crawler/delivery_handlers.py`
- Modify: `services/crawler/item_handlers.py`
- Modify: `services/crawler/run_handlers.py`
- Modify: `admin/routes_crawler_v2_api.py`
- Test: `tests/integration/test_admin_crawler_v2_api.py`
- Test: `tests/unit/test_crawler_sqlite_endpoint_regressions.py`

- [ ] **Step 1: Update tests to expect V2 IDs**

Update tests so:

- poster `id` is `article.id`;
- poster `tid` is legacy `article.tid`;
- delivery writes `crawler_delivery_tasks.article_id`;
- cleanup filters on `created_at`;
- dashboard aggregates by `source` and `created_at`.

- [ ] **Step 2: Run admin tests and confirm red**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_admin_crawler_v2_api.py tests/unit/test_crawler_sqlite_endpoint_regressions.py
```

Expected: fails on legacy SQL references.

- [ ] **Step 3: Update services and BFF**

Required SQL shape:

```sql
SELECT
  a.id AS id,
  a.id AS article_id,
  a.tid AS tid,
  a.title,
  a.publish_date,
  a.magnet,
  a.preview_images,
  a.detail_url,
  a.size,
  a.section,
  a.category,
  a.source,
  a.created_at,
  a.updated_at,
  a.sub_type,
  a.number
FROM public.article a
```

Delivery load query:

```sql
SELECT id AS article_id, magnet
FROM public.article
WHERE id=$1
```

Detail join:

```sql
LEFT JOIN public.article_meta m ON m.article_id = a.id
```

- [ ] **Step 4: Run admin tests and confirm green**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_admin_crawler_v2_api.py tests/unit/test_crawler_sqlite_endpoint_regressions.py
```

Expected: all selected tests pass.

- [ ] **Step 5: Commit admin and BFF migration**

Run:

```bash
git add services/crawler admin/routes_crawler_v2_api.py tests/integration/test_admin_crawler_v2_api.py tests/unit/test_crawler_sqlite_endpoint_regressions.py
git commit -m "refactor(crawler): 适配 NSFW v2 内容主键"
```

## Task 7: Update Subscription, Delivery Queue, Bot, and Cover Paths

**Files:**
- Modify: `crawler/subscriptions/store.py`
- Modify: `crawler/subscriptions/scans.py`
- Modify: `crawler/queue/delivery.py`
- Modify: `crawler/delivery_notify.py`
- Modify: `crawler/cover_cache.py`
- Modify: `crawler/loop_terminal_flow.py`
- Modify: `tg_bot/features/crawler/handlers.py`
- Test: `tests/integration/test_tg_crawler_panel_flow.py`
- Test: `tests/unit/test_crawler_usecases_pr3.py`
- Test: `tests/unit/test_crawler_sqlite_queue_concurrency.py`

- [ ] **Step 1: Update tests to use `article_id`**

Adjust fixtures and assertions:

- delivery task rows use `article_id`;
- subscription matching returns `article.id AS id`;
- bot display can show legacy `tid` only as metadata.

- [ ] **Step 2: Run tests and confirm red**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_tg_crawler_panel_flow.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_sqlite_queue_concurrency.py
```

Expected: fails on old `item_id` or `tid` references.

- [ ] **Step 3: Update runtime paths**

Change behavior:

- subscription rule query selects `id AS id` from `public.article`;
- `enqueue_delivery_for_item(...)` becomes `enqueue_delivery_for_article(...)` or keeps the public function name while writing `article_id`;
- queue workers update `crawler_delivery_tasks.article_id`;
- cover cache loads by `article.id`;
- terminal and bot commands search/detail by `article.id`.

- [ ] **Step 4: Run tests and confirm green**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_tg_crawler_panel_flow.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_sqlite_queue_concurrency.py
```

Expected: all selected tests pass.

- [ ] **Step 5: Commit runtime path migration**

Run:

```bash
git add crawler tg_bot tests/integration/test_tg_crawler_panel_flow.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_sqlite_queue_concurrency.py
git commit -m "refactor(crawler): 统一订阅和投递引用 article.id"
```

## Task 8: Real Data Dry-Run and Apply

**Files:**
- Runtime data inputs: `data/crawler/nsfw.db`, `data/crawler/public.db`, `data/crawler/crawler.db`
- Tool: `tools/migrate_nsfw_sqlite_v2.py`

- [ ] **Step 1: Stop writers**

Stop app, crawler workers, scheduler, delivery workers, bot-triggered crawler execution, and any local process that can write `data/crawler/public.db` or `data/crawler/crawler.db`.

- [ ] **Step 2: Run dry-run**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 tools/migrate_nsfw_sqlite_v2.py --nsfw-db data/crawler/nsfw.db --public-db data/crawler/public.db --crawler-db data/crawler/crawler.db --backup-dir data/crawler/backups --dry-run
```

Expected:

- `source_rows=415505`
- `duplicate_detail_url=0`
- `duplicate_source_tid=0`
- `duplicate_source_magnet_groups` is reported and not fatal
- official `public.db` and `crawler.db` are unchanged

- [ ] **Step 3: Apply migration**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 tools/migrate_nsfw_sqlite_v2.py --nsfw-db data/crawler/nsfw.db --public-db data/crawler/public.db --crawler-db data/crawler/crawler.db --backup-dir data/crawler/backups --apply
```

Expected:

- timestamped backups exist under `data/crawler/backups`;
- `public.db` and `crawler.db` are atomically replaced after validation;
- `nsfw.db` remains unchanged.

- [ ] **Step 4: Verify migrated database counts**

Run:

```bash
sqlite3 data/crawler/public.db "SELECT COUNT(*) FROM article; SELECT COUNT(*) FROM article_meta; SELECT COUNT(*) FROM article_flags;"
sqlite3 data/crawler/public.db "SELECT source, COUNT(*) FROM article GROUP BY source ORDER BY 2 DESC;"
sqlite3 data/crawler/crawler.db ".tables"
```

Expected:

- `article = 415505`
- `article_meta = 415505`
- `article_flags = 415505`
- source distribution includes `sehuatang` and `x1080x`
- `crawler_items` is absent
- `crawler_offline_tasks` is absent

## Task 9: Full Verification and Cleanup

**Files:**
- All files changed by Tasks 1-7.

- [ ] **Step 1: Run focused regression suite**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_admin_crawler_v2_api.py tests/unit/test_crawler_sqlite_endpoint_regressions.py tests/unit/crawler/test_sqlite_v2_schema_contract.py tests/unit/crawler/test_nsfw_sqlite_migration.py
```

Expected: all selected tests pass.

- [ ] **Step 2: Run lint**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache crawler services admin tg_bot tools tests/unit/crawler tests/integration/test_admin_crawler_v2_api.py
```

Expected: no lint errors.

- [ ] **Step 3: Clean transient files**

Run:

```bash
npm run clean
```

Expected: transient caches removed or reported clean.

- [ ] **Step 4: Final git safety checks**

Run:

```bash
git status --short
git diff --check
```

Expected: no unintended generated files; no whitespace errors.

## Rollback

- Stop app/crawler/bot writers.
- Restore `public.db` and `crawler.db` from the latest timestamped backup under `data/crawler/backups`.
- Keep `nsfw.db` unchanged as the historical migration source.
- Roll back code and database together, because V2 code expects `article.id`, `article_meta.article_id`, and `crawler_delivery_tasks.article_id`.

## Assumptions

- The current dirty `main` worktree is unrelated and must not be reverted, moved, or cleaned by this migration.
- `nsfw.db` remains a local migration input and is not committed.
- Database files are not committed unless a later repository policy explicitly requires that.
- The migration intentionally discards old `public.db` and `crawler.db` data after backing them up.
- `article.id` is the only internal content foreign key after migration.
- `article.tid` is retained for historical display and lookup, not for joins.
- `(source, magnet)` is not unique because existing source data already has duplicate groups.
- `detail_url` and `(source, tid)` are hard uniqueness boundaries during migration.
- `article_flags.emby` stores old `nsfw.emby`.
- The plan is intentionally large because the user chose the long-term optimal migration over a small compatibility patch.
