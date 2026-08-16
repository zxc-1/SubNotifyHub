from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import crawler.db.migrations as migrations_mod
from crawler.db.migrations import Migration, ensure_crawler_plan_keywords_column, run_crawler_migrations
from crawler.db.sqlite import create_sqlite_pool, run_ddl


def _norm_sql(sql: str) -> str:
    return " ".join(str(sql).split())


def test_crawler_migrations_repair_partial_trace_table_and_record_registry(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await pool.execute(
            """
            CREATE TABLE crawler.crawler_plans (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              enabled INTEGER NOT NULL DEFAULT 1,
              sources TEXT NOT NULL DEFAULT '[]',
              sections TEXT NOT NULL DEFAULT '{}',
              discover_mode TEXT NOT NULL DEFAULT 'stop_tid',
              page_limit INTEGER NOT NULL DEFAULT 9,
              cron_enabled INTEGER NOT NULL DEFAULT 0,
              cron_expr TEXT NOT NULL DEFAULT '0 3 * * *',
              last_run_at TEXT,
              last_run_summary TEXT NOT NULL DEFAULT '{}',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await pool.execute(
            """
            CREATE TABLE crawler.detail_fetch_attempts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              source TEXT NOT NULL,
              step TEXT NOT NULL
            )
            """
        )
        await pool.execute("INSERT INTO crawler.detail_fetch_attempts (source, step) VALUES ('sehuatang', 'fetch_detail')")

        await run_crawler_migrations(pool)
        await run_crawler_migrations(pool)

        plan_cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.table_info('crawler_plans')")}
        assert "keywords" in plan_cols

        trace_cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.table_info('detail_fetch_attempts')")}
        assert {"run_id", "job_id", "source", "step", "html_len", "magnet_count", "fetch_meta"}.issubset(trace_cols)

        trace_indexes = {row["name"] for row in await pool.fetchall("PRAGMA crawler.index_list('detail_fetch_attempts')")}
        assert {"idx_detail_fetch_attempts_job", "idx_detail_fetch_attempts_run"}.issubset(trace_indexes)

        trace_job_index_cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.index_info('idx_detail_fetch_attempts_job')")}
        assert {"job_id", "source"} == trace_job_index_cols

        trace_run_index_cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.index_info('idx_detail_fetch_attempts_run')")}
        assert {"run_id", "source", "created_at"} == trace_run_index_cols

        registry_cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.table_info('schema_migrations')")}
        assert {"id", "applied_at"}.issubset(registry_cols)

        applied = await pool.fetchall("SELECT id FROM crawler.schema_migrations ORDER BY id")
        assert [row["id"] for row in applied] == [
            "20260509_01_crawler_plans_keywords",
            "20260509_02_detail_fetch_attempts",
            "20260706_01_external_metadata_cache",
            "20260712_01_section_alias_seed",
            "20260816_01_delivery_target_v2",
        ]

        await pool.close()

    asyncio.run(scenario())


def test_run_crawler_migrations_recovers_repair_table_after_crash_resume(tmp_path: Path) -> None:
    async def scenario(*, create_empty_main: bool) -> None:
        pool = await create_sqlite_pool(str(tmp_path / f"repair-{int(create_empty_main)}.db"))
        await pool.execute(
            """
            CREATE TABLE crawler.crawler_plans (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              enabled INTEGER NOT NULL DEFAULT 1,
              sources TEXT NOT NULL DEFAULT '[]',
              sections TEXT NOT NULL DEFAULT '{}',
              discover_mode TEXT NOT NULL DEFAULT 'stop_tid',
              page_limit INTEGER NOT NULL DEFAULT 9,
              cron_enabled INTEGER NOT NULL DEFAULT 0,
              cron_expr TEXT NOT NULL DEFAULT '0 3 * * *',
              last_run_at TEXT,
              last_run_summary TEXT NOT NULL DEFAULT '{}',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await pool.execute(migrations_mod._build_create_table_sql(table_name="detail_fetch_attempts__repair"))
        await pool.execute(
            """
            INSERT INTO crawler.detail_fetch_attempts__repair (
              id, run_id, job_id, source, external_id, detail_url, step, fetch_url,
              success, page_state, status, html_len, magnet_count, magnet_preview,
              error, fetch_meta, created_at
            ) VALUES (
              7, 'run-7', 'job-7', 'sehuatang', 'tid-7', 'https://detail/7', 'fetch_detail', 'https://fetch/7',
              1, 'ready', 200, 321, 2, 'magnet:?xt=urn:btih:test',
              NULL, '{"from":"repair"}', '2026-05-09 00:00:00'
            )
            """
        )
        if create_empty_main:
            await pool.execute(migrations_mod._build_create_table_sql(table_name="detail_fetch_attempts"))

        await run_crawler_migrations(pool)

        repair_exists = await pool.fetchone_optional(
            "SELECT name FROM crawler.sqlite_master WHERE type='table' AND name=$1",
            "detail_fetch_attempts__repair",
        )
        assert repair_exists is None

        rows = await pool.fetchall(
            """
            SELECT id, run_id, job_id, source, step, html_len, magnet_count, fetch_meta
            FROM crawler.detail_fetch_attempts
            """
        )
        assert rows == [
            {
                "id": 7,
                "run_id": "run-7",
                "job_id": "job-7",
                "source": "sehuatang",
                "step": "fetch_detail",
                "html_len": 321,
                "magnet_count": 2,
                "fetch_meta": '{"from":"repair"}',
            }
        ]

        trace_indexes = {row["name"] for row in await pool.fetchall("PRAGMA crawler.index_list('detail_fetch_attempts')")}
        assert {"idx_detail_fetch_attempts_job", "idx_detail_fetch_attempts_run"}.issubset(trace_indexes)

        await pool.close()

    asyncio.run(scenario(create_empty_main=False))
    asyncio.run(scenario(create_empty_main=True))


@pytest.mark.asyncio
async def test_ensure_crawler_plan_keywords_column_ignores_duplicate_column_race() -> None:
    class _Pool:
        def __init__(self) -> None:
            self.executed: list[str] = []

        async def fetchall(self, sql: str):
            assert sql == "PRAGMA crawler.table_info('crawler_plans')"
            return [{"name": "id"}, {"name": "name"}]

        async def execute(self, sql: str, *_args):
            self.executed.append(sql)
            raise RuntimeError("duplicate column name: keywords")

    pool = _Pool()

    await ensure_crawler_plan_keywords_column(pool)

    assert pool.executed == ["ALTER TABLE crawler.crawler_plans ADD COLUMN keywords TEXT NOT NULL DEFAULT '[]'"]


@pytest.mark.asyncio
async def test_run_crawler_migrations_skips_already_registered_migration(monkeypatch: pytest.MonkeyPatch) -> None:
    applied: list[str] = []

    async def _skip(_pool) -> None:
        applied.append("skip")

    async def _run(_pool) -> None:
        applied.append("run")

    monkeypatch.setattr(
        migrations_mod,
        "_MIGRATIONS",
        (
            Migration("already-applied", _skip),
            Migration("needs-apply", _run),
        ),
    )

    class _Pool:
        def __init__(self) -> None:
            self.recorded: list[str] = []

        async def fetchone_optional(self, sql: str, migration_id: str):
            assert sql == "SELECT id FROM crawler.schema_migrations WHERE id=$1"
            if migration_id == "already-applied":
                return {"id": migration_id}
            return None

        async def execute(self, sql: str, *args):
            if sql.startswith("INSERT OR IGNORE INTO crawler.schema_migrations"):
                self.recorded.append(str(args[0]))

    pool = _Pool()

    await run_crawler_migrations(pool)

    assert applied == ["run"]
    assert pool.recorded == ["needs-apply"]


@pytest.mark.asyncio
async def test_run_crawler_migrations_does_not_record_registry_when_apply_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _boom(_pool) -> None:
        raise RuntimeError("broken migration")

    monkeypatch.setattr(migrations_mod, "_MIGRATIONS", (Migration("broken", _boom),))

    class _Pool:
        def __init__(self) -> None:
            self.executed: list[str] = []

        async def fetchone_optional(self, sql: str, *_args):
            assert sql == "SELECT id FROM crawler.schema_migrations WHERE id=$1"
            return None

        async def execute(self, sql: str, *_args):
            self.executed.append(_norm_sql(sql))

    pool = _Pool()

    with pytest.raises(RuntimeError, match="broken migration"):
        await run_crawler_migrations(pool)

    insert_sqls = [sql for sql in pool.executed if sql.startswith("INSERT") and "crawler.schema_migrations" in sql]

    assert insert_sqls == []


def test_sqlite_ddl_creates_external_metadata_cache_for_new_db(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "new.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.table_info('external_metadata_cache')")}
        assert {"provider", "number", "actors_json", "preview_urls_json", "status", "error_message", "expires_at"}.issubset(cols)

        indexes = {row["name"] for row in await pool.fetchall("PRAGMA crawler.index_list('external_metadata_cache')")}
        assert {
            "uq_external_metadata_provider_number",
            "idx_external_metadata_expires_at",
            "idx_external_metadata_status_last_failed_at",
        }.issubset(indexes)

        await pool.close()

    asyncio.run(scenario())


def test_run_crawler_migrations_creates_external_metadata_cache_for_existing_db(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "existing.db"))
        await pool.execute(
            """
            CREATE TABLE crawler.crawler_plans (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              enabled INTEGER NOT NULL DEFAULT 1,
              sources TEXT NOT NULL DEFAULT '[]',
              sections TEXT NOT NULL DEFAULT '{}',
              discover_mode TEXT NOT NULL DEFAULT 'stop_tid',
              page_limit INTEGER NOT NULL DEFAULT 9,
              cron_enabled INTEGER NOT NULL DEFAULT 0,
              cron_expr TEXT NOT NULL DEFAULT '0 3 * * *',
              last_run_at TEXT,
              last_run_summary TEXT NOT NULL DEFAULT '{}',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        await run_crawler_migrations(pool)

        cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.table_info('external_metadata_cache')")}
        assert {"provider", "number", "raw_json", "status", "last_failed_at", "updated_at"}.issubset(cols)

        applied = {row["id"] for row in await pool.fetchall("SELECT id FROM crawler.schema_migrations")}
        assert "20260706_01_external_metadata_cache" in applied

        await pool.close()

    asyncio.run(scenario())


def test_delivery_target_migration_backfills_legacy_key_without_rewriting_path(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "delivery-target-v2.db"))
        await pool.execute(
            """
            CREATE TABLE crawler.crawler_plans (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              enabled INTEGER NOT NULL DEFAULT 1,
              sources TEXT NOT NULL DEFAULT '[]',
              sections TEXT NOT NULL DEFAULT '{}',
              discover_mode TEXT NOT NULL DEFAULT 'stop_tid',
              page_limit INTEGER NOT NULL DEFAULT 9,
              cron_enabled INTEGER NOT NULL DEFAULT 0,
              cron_expr TEXT NOT NULL DEFAULT '0 3 * * *',
              last_run_at TEXT,
              last_run_summary TEXT NOT NULL DEFAULT '{}',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await pool.execute(
            """
            CREATE TABLE crawler.crawler_delivery_tasks (
              id TEXT PRIMARY KEY,
              article_id INTEGER NOT NULL,
              deliver_to TEXT NOT NULL,
              magnet TEXT NOT NULL,
              save_path TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'pending',
              meta TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        await pool.execute(
            """
            CREATE UNIQUE INDEX crawler.uq_delivery_article_target_path
              ON crawler_delivery_tasks(article_id, deliver_to, save_path)
            """
        )
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks
              (id, article_id, deliver_to, magnet, save_path, status, meta)
            VALUES ('legacy-1', 7, '115', 'magnet:?xt=urn:btih:legacy', 'Movies', 'pending', '{}')
            """
        )

        await run_crawler_migrations(pool)
        await run_crawler_migrations(pool)

        cols = {row["name"] for row in await pool.fetchall("PRAGMA crawler.table_info('crawler_delivery_tasks')")}
        assert {"directory_cid", "target_key"}.issubset(cols)
        row = await pool.fetchone_optional(
            "SELECT save_path, directory_cid, target_key FROM crawler.crawler_delivery_tasks WHERE article_id=$1",
            7,
        )
        assert row == {
            "save_path": "Movies",
            "directory_cid": None,
            "target_key": "legacy:115:Movies",
        }

        indexes = {row["name"] for row in await pool.fetchall("PRAGMA crawler.index_list('crawler_delivery_tasks')")}
        assert "uq_delivery_article_target_key" in indexes
        assert "uq_delivery_article_target_path" not in indexes

        applied = {row["id"] for row in await pool.fetchall("SELECT id FROM crawler.schema_migrations")}
        assert "20260816_01_delivery_target_v2" in applied

        await pool.close()

    asyncio.run(scenario())


def test_run_crawler_migrations_seeds_section_aliases(tmp_path: Path) -> None:
    from crawler.db.section_aliases import SECTION_ALIAS_SEED

    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "alias-seed.db"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

        await run_crawler_migrations(pool)

        rows = await pool.fetchall("SELECT source, alias_name, canonical_name FROM public.crawler_section_alias ORDER BY source, alias_name")
        seeded = {(r["source"], r["alias_name"], r["canonical_name"]) for r in rows}
        assert seeded == set(SECTION_ALIAS_SEED)

        applied = {row["id"] for row in await pool.fetchall("SELECT id FROM crawler.schema_migrations")}
        assert "20260712_01_section_alias_seed" in applied

        # 幂等 + 不覆盖用户手工修改：改一条，重跑 migration 不应被种子覆盖。
        await pool.execute(
            "UPDATE public.crawler_section_alias SET canonical_name=$1 WHERE source=$2 AND alias_name=$3",
            "手工规范名",
            "t66y",
            "欧美原创",
        )
        await run_crawler_migrations(pool)
        row = await pool.fetchone_optional(
            "SELECT canonical_name FROM public.crawler_section_alias WHERE source=$1 AND alias_name=$2",
            "t66y",
            "欧美原创",
        )
        assert row["canonical_name"] == "手工规范名"

        await pool.close()

    asyncio.run(scenario())
