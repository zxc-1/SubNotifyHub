from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable

from crawler.db.section_aliases import SECTION_ALIAS_SEED
from crawler.db.sqlite import SQLitePool

MigrationFn = Callable[[SQLitePool], Awaitable[None]]

_DETAIL_FETCH_ATTEMPTS_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "INTEGER PRIMARY KEY AUTOINCREMENT"),
    ("run_id", "TEXT"),
    ("job_id", "TEXT"),
    ("source", "TEXT NOT NULL"),
    ("external_id", "TEXT"),
    ("detail_url", "TEXT"),
    ("step", "TEXT NOT NULL"),
    ("fetch_url", "TEXT"),
    ("success", "INTEGER NOT NULL DEFAULT 0"),
    ("page_state", "TEXT"),
    ("status", "INTEGER"),
    ("html_len", "INTEGER NOT NULL DEFAULT 0"),
    ("magnet_count", "INTEGER NOT NULL DEFAULT 0"),
    ("magnet_preview", "TEXT"),
    ("error", "TEXT"),
    ("fetch_meta", "TEXT NOT NULL DEFAULT '{}'"),
    ("created_at", "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP"),
)

_DETAIL_FETCH_ATTEMPTS_BACKFILL_SQL: dict[str, str] = {
    "id": "NULL",
    "run_id": "NULL",
    "job_id": "NULL",
    "source": "''",
    "external_id": "NULL",
    "detail_url": "NULL",
    "step": "''",
    "fetch_url": "NULL",
    "success": "0",
    "page_state": "NULL",
    "status": "NULL",
    "html_len": "0",
    "magnet_count": "0",
    "magnet_preview": "NULL",
    "error": "NULL",
    "fetch_meta": "'{}'",
    "created_at": "CURRENT_TIMESTAMP",
}
_DETAIL_FETCH_ATTEMPTS_COLUMN_NAMES: tuple[str, ...] = tuple(name for name, _definition in _DETAIL_FETCH_ATTEMPTS_COLUMNS)


@dataclass(frozen=True, slots=True)
class Migration:
    id: str
    apply: MigrationFn


async def _ensure_registry(pool: SQLitePool) -> None:
    await pool.execute(
        """
        CREATE TABLE IF NOT EXISTS crawler.schema_migrations (
          id TEXT PRIMARY KEY,
          applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _build_create_table_sql(*, table_name: str) -> str:
    columns_sql = ",\n          ".join(f"{name} {definition}" for name, definition in _DETAIL_FETCH_ATTEMPTS_COLUMNS)
    return f"""
        CREATE TABLE IF NOT EXISTS crawler.{table_name} (
          {columns_sql}
        )
        """


def _build_detail_fetch_attempts_select_sql(existing_columns: set[str]) -> str:
    return ", ".join(
        f"{name} AS {name}" if name.lower() in existing_columns else f"{_DETAIL_FETCH_ATTEMPTS_BACKFILL_SQL[name]} AS {name}"
        for name in _DETAIL_FETCH_ATTEMPTS_COLUMN_NAMES
    )


async def _list_columns(pool: SQLitePool, *, schema: str, table: str) -> set[str]:
    rows = await pool.fetchall(f"PRAGMA {schema}.table_info('{table}')")
    return {str((row or {}).get("name") or "").strip().lower() for row in rows or []}


async def _table_exists(pool: SQLitePool, *, schema: str, table: str) -> bool:
    row = await pool.fetchone_optional(
        f"SELECT name FROM {schema}.sqlite_master WHERE type='table' AND name=$1",
        table,
    )
    return row is not None


async def _row_count(pool: SQLitePool, *, schema: str, table: str) -> int:
    row = await pool.fetchone_optional(f"SELECT COUNT(*) AS count FROM {schema}.{table}")
    return int((row or {}).get("count") or 0)


async def _column_exists(pool: SQLitePool, *, schema: str, table: str, column: str) -> bool:
    return column.strip().lower() in await _list_columns(pool, schema=schema, table=table)


def _is_duplicate_column_error(exc: Exception, *, column: str) -> bool:
    message = str(exc or "").strip().lower()
    return "duplicate column name" in message and column.strip().lower() in message


async def ensure_crawler_plan_keywords_column(pool: SQLitePool) -> None:
    if await _column_exists(pool, schema="crawler", table="crawler_plans", column="keywords"):
        return
    try:
        await pool.execute("ALTER TABLE crawler.crawler_plans ADD COLUMN keywords TEXT NOT NULL DEFAULT '[]'")
    except Exception as exc:
        if _is_duplicate_column_error(exc, column="keywords"):
            return
        raise


async def _restore_detail_fetch_attempts_repair_if_needed(pool: SQLitePool) -> None:
    repair_table = "detail_fetch_attempts__repair"
    main_table = "detail_fetch_attempts"
    if not await _table_exists(pool, schema="crawler", table=repair_table):
        return

    insert_columns = ", ".join(_DETAIL_FETCH_ATTEMPTS_COLUMN_NAMES)
    repair_columns = await _list_columns(pool, schema="crawler", table=repair_table)
    repair_select_columns = _build_detail_fetch_attempts_select_sql(repair_columns)
    repair_complete = all(name.lower() in repair_columns for name in _DETAIL_FETCH_ATTEMPTS_COLUMN_NAMES)

    if not await _table_exists(pool, schema="crawler", table=main_table):
        if repair_complete:
            await pool.execute(f"ALTER TABLE crawler.{repair_table} RENAME TO {main_table}")
            return
        await pool.execute(_build_create_table_sql(table_name=main_table))
        await pool.execute(
            f"""
            INSERT INTO crawler.{main_table} ({insert_columns})
            SELECT {repair_select_columns}
            FROM crawler.{repair_table}
            """
        )
        await pool.execute(f"DROP TABLE crawler.{repair_table}")
        return

    main_columns = await _list_columns(pool, schema="crawler", table=main_table)
    main_complete = all(name.lower() in main_columns for name in _DETAIL_FETCH_ATTEMPTS_COLUMN_NAMES)
    main_count = await _row_count(pool, schema="crawler", table=main_table)
    repair_count = await _row_count(pool, schema="crawler", table=repair_table)

    if main_complete and main_count > 0:
        if repair_count > 0:
            await pool.execute(
                f"""
                INSERT OR REPLACE INTO crawler.{main_table} ({insert_columns})
                SELECT {repair_select_columns}
                FROM crawler.{repair_table}
                """
            )
        await pool.execute(f"DROP TABLE crawler.{repair_table}")
        return

    if main_count > 0:
        main_select_columns = _build_detail_fetch_attempts_select_sql(main_columns)
        await pool.execute(
            f"""
            INSERT OR IGNORE INTO crawler.{repair_table} ({insert_columns})
            SELECT {main_select_columns}
            FROM crawler.{main_table}
            """
        )
    await pool.execute(f"DROP TABLE crawler.{main_table}")
    if repair_complete:
        await pool.execute(f"ALTER TABLE crawler.{repair_table} RENAME TO {main_table}")
        return
    await pool.execute(_build_create_table_sql(table_name=main_table))
    await pool.execute(
        f"""
        INSERT INTO crawler.{main_table} ({insert_columns})
        SELECT {repair_select_columns}
        FROM crawler.{repair_table}
        """
    )
    await pool.execute(f"DROP TABLE crawler.{repair_table}")


async def _migrate_detail_fetch_attempts(pool: SQLitePool) -> None:
    await _restore_detail_fetch_attempts_repair_if_needed(pool)
    await pool.execute(_build_create_table_sql(table_name="detail_fetch_attempts"))
    existing_columns = await _list_columns(pool, schema="crawler", table="detail_fetch_attempts")
    expected_columns = list(_DETAIL_FETCH_ATTEMPTS_COLUMN_NAMES)
    missing_columns = [name for name in expected_columns if name.lower() not in existing_columns]

    if missing_columns:
        repair_table = "detail_fetch_attempts__repair"
        select_columns = _build_detail_fetch_attempts_select_sql(existing_columns)
        insert_columns = ", ".join(expected_columns)
        await pool.execute(f"DROP TABLE IF EXISTS crawler.{repair_table}")
        await pool.execute(_build_create_table_sql(table_name=repair_table))
        await pool.execute(
            f"""
            INSERT INTO crawler.{repair_table} ({insert_columns})
            SELECT {select_columns}
            FROM crawler.detail_fetch_attempts
            """
        )
        await pool.execute("DROP TABLE crawler.detail_fetch_attempts")
        await pool.execute(f"ALTER TABLE crawler.{repair_table} RENAME TO detail_fetch_attempts")

    await pool.execute("CREATE INDEX IF NOT EXISTS crawler.idx_detail_fetch_attempts_job ON detail_fetch_attempts(job_id, source)")
    await pool.execute("CREATE INDEX IF NOT EXISTS crawler.idx_detail_fetch_attempts_run ON detail_fetch_attempts(run_id, source, created_at)")


async def _ensure_external_metadata_cache(pool: SQLitePool) -> None:
    await pool.execute(
        """
        CREATE TABLE IF NOT EXISTS crawler.external_metadata_cache (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          provider TEXT NOT NULL,
          number TEXT NOT NULL,
          provider_url TEXT,
          title TEXT,
          release_date TEXT,
          studio TEXT,
          actors_json TEXT NOT NULL DEFAULT '[]',
          tags_json TEXT NOT NULL DEFAULT '[]',
          cover_url TEXT,
          preview_urls_json TEXT NOT NULL DEFAULT '[]',
          summary TEXT,
          rating REAL,
          raw_json TEXT NOT NULL DEFAULT '{}',
          status TEXT NOT NULL DEFAULT 'failed' CHECK (status IN ('success', 'failed', 'refreshing')),
          error_message TEXT,
          last_failed_at TEXT,
          fetched_at TEXT,
          expires_at TEXT,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await pool.execute("CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_external_metadata_provider_number ON external_metadata_cache(provider, number)")
    await pool.execute("CREATE INDEX IF NOT EXISTS crawler.idx_external_metadata_expires_at ON external_metadata_cache(expires_at)")
    await pool.execute("CREATE INDEX IF NOT EXISTS crawler.idx_external_metadata_status_last_failed_at ON external_metadata_cache(status, last_failed_at)")


async def _ensure_delivery_target_columns(pool: SQLitePool) -> None:
    if not await _table_exists(pool, schema="crawler", table="crawler_delivery_tasks"):
        return

    if not await _column_exists(pool, schema="crawler", table="crawler_delivery_tasks", column="directory_cid"):
        await pool.execute("ALTER TABLE crawler.crawler_delivery_tasks ADD COLUMN directory_cid INTEGER")
    if not await _column_exists(pool, schema="crawler", table="crawler_delivery_tasks", column="target_key"):
        await pool.execute("ALTER TABLE crawler.crawler_delivery_tasks ADD COLUMN target_key TEXT NOT NULL DEFAULT ''")

    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET target_key = 'legacy:' || deliver_to || ':' || save_path
        WHERE COALESCE(target_key, '') = ''
        """
    )
    await pool.execute("DROP INDEX IF EXISTS crawler.uq_delivery_article_target_path")
    await pool.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_delivery_article_target_key
          ON crawler_delivery_tasks(article_id, deliver_to, target_key)
        """
    )


async def _seed_section_aliases(pool: SQLitePool) -> None:
    """把 section 别名种子写入 crawler_section_alias（抓取侧名 → 库内规范名）。

    别名映射是运行时数据、存 DB（唯一存放处），此处仅为“重建库不丢种子”兜底。
    用 INSERT OR IGNORE：绝不覆盖用户后来手工调整过的别名，只补空缺。
    """

    await pool.execute(
        """
        CREATE TABLE IF NOT EXISTS public.crawler_section_alias (
          source TEXT NOT NULL DEFAULT '',
          alias_name TEXT NOT NULL,
          canonical_name TEXT NOT NULL,
          PRIMARY KEY (source, alias_name)
        )
        """
    )
    for source, alias_name, canonical_name in SECTION_ALIAS_SEED:
        await pool.execute(
            """
            INSERT OR IGNORE INTO public.crawler_section_alias (source, alias_name, canonical_name)
            VALUES ($1, $2, $3)
            """,
            source,
            alias_name,
            canonical_name,
        )


_MIGRATIONS: tuple[Migration, ...] = (
    Migration("20260509_01_crawler_plans_keywords", ensure_crawler_plan_keywords_column),
    Migration("20260509_02_detail_fetch_attempts", _migrate_detail_fetch_attempts),
    Migration("20260706_01_external_metadata_cache", _ensure_external_metadata_cache),
    Migration("20260712_01_section_alias_seed", _seed_section_aliases),
    Migration("20260816_01_delivery_target_v2", _ensure_delivery_target_columns),
)


async def run_crawler_migrations(pool: SQLitePool) -> None:
    await _ensure_registry(pool)
    for migration in _MIGRATIONS:
        row = await pool.fetchone_optional("SELECT id FROM crawler.schema_migrations WHERE id=$1", migration.id)
        if row:
            continue
        await migration.apply(pool)
        # applied_at 记录的是“本次已确保/回填完成”的时间，不追求复杂审计链。
        await pool.execute(
            "INSERT OR IGNORE INTO crawler.schema_migrations (id, applied_at) VALUES ($1, CURRENT_TIMESTAMP)",
            migration.id,
        )
