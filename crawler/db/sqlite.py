from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Sequence

from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.logging import get_biz_logger

try:
    import aiosqlite  # type: ignore
except Exception:  # pragma: no cover
    aiosqlite = None  # type: ignore


biz = get_biz_logger(__name__)


_CAST_RE = re.compile(r"::[A-Za-z_][A-Za-z0-9_]*")
_PLACEHOLDER_RE = re.compile(r"\$(\d+)")
_FOR_UPDATE_RE = re.compile(r"\s+FOR\s+UPDATE\s+SKIP\s+LOCKED", re.IGNORECASE)
_ILIKE_RE = re.compile(r"\bILIKE\b", re.IGNORECASE)
_UPDATE_ALIAS_RE = re.compile(
    r"\bUPDATE\s+([A-Za-z_][A-Za-z0-9_\.]*)\s+([A-Za-z_][A-Za-z0-9_]*)\s+SET\b",
    re.IGNORECASE,
)


class SQLiteUnavailable(RuntimeError):
    pass


def _exc_reason(exc: BaseException) -> str:
    message = str(exc)
    if message:
        return f"{type(exc).__name__}: {message}"
    return type(exc).__name__


@dataclass
class SQLitePool:
    db_path: str
    public_db_path: str
    pool: Any

    @staticmethod
    def _bind_arg(v: Any) -> Any:
        if isinstance(v, (dict, list)):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, (datetime, date)):
            return v.isoformat()
        if isinstance(v, uuid.UUID):
            return str(v)
        return v

    @staticmethod
    def _remap_placeholders(sql: str, args: Sequence[Any]) -> tuple[str, list[Any]]:
        indices: list[int] = []

        def _repl(m: re.Match[str]) -> str:
            i = int(m.group(1)) - 1
            indices.append(i)
            return "?"

        out = _PLACEHOLDER_RE.sub(_repl, sql)
        if not indices:
            return out, [SQLitePool._bind_arg(a) for a in args]

        remapped: list[Any] = []
        for i in indices:
            if 0 <= i < len(args):
                remapped.append(SQLitePool._bind_arg(args[i]))
            else:
                remapped.append(None)
        return out, remapped

    @staticmethod
    def _rewrite_sql(sql: str, args: Sequence[Any]) -> tuple[str, list[Any]]:
        s = str(sql or "")
        lower = s.lower()

        # PostgreSQL advisory locks are not needed on SQLite.
        if "pg_advisory_lock" in lower or "pg_advisory_unlock" in lower or "pg_advisory_xact_lock" in lower:
            return "SELECT 1", []

        # Common PostgreSQL -> SQLite rewrites.
        s = _FOR_UPDATE_RE.sub("", s)
        s = _ILIKE_RE.sub("LIKE", s)
        s = _strip_update_aliases(s)

        # interval helpers
        s = re.sub(
            r"now\(\)\s*\+\s*make_interval\(\s*secs\s*=>\s*(\$\d+|\?)\s*\)",
            r"datetime('now', '+' || \1 || ' seconds')",
            s,
            flags=re.IGNORECASE,
        )
        s = re.sub(
            r"now\(\)\s*-\s*make_interval\(\s*secs\s*=>\s*(\$\d+|\?)\s*\)",
            r"datetime('now', '-' || \1 || ' seconds')",
            s,
            flags=re.IGNORECASE,
        )

        # now() fallback
        s = re.sub(r"\bnow\(\)", "CURRENT_TIMESTAMP", s, flags=re.IGNORECASE)

        # Strip explicit casts ($1::uuid / '{}'::jsonb ...)
        s = _CAST_RE.sub("", s)

        # LEFT(expr, n) -> substr(expr, 1, n)
        s = re.sub(r"\bleft\s*\(", "substr(", s, flags=re.IGNORECASE)

        return SQLitePool._remap_placeholders(s, args)

    async def execute(self, sql: str, *args: Any) -> str:
        async with self.pool.acquire() as conn:
            stmt, vals = self._rewrite_sql(sql, args)
            cur = await conn._raw.execute(stmt, vals)
            await conn._raw.commit()
            rc = cur.rowcount if getattr(cur, "rowcount", None) is not None else -1
            return f"UPDATE {max(rc, 0)}"

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            stmt, vals = self._rewrite_sql(sql, args)
            cur = await conn._raw.execute(stmt, vals)
            rows = await cur.fetchall()
            if _is_mutating_sql(stmt):
                await conn._raw.commit()
            return [_row_to_dict(r) for r in rows or []]

    async def fetchrow(self, sql: str, *args: Any) -> Optional[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            stmt, vals = self._rewrite_sql(sql, args)
            cur = await conn._raw.execute(stmt, vals)
            row = await cur.fetchone()
            if _is_mutating_sql(stmt):
                await conn._raw.commit()
            return _row_to_dict(row) if row is not None else None

    async def fetchall(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        return await self.fetch(sql, *args)

    async def fetchone_optional(self, sql: str, *args: Any) -> Optional[dict[str, Any]]:
        return await self.fetchrow(sql, *args)

    async def fetchone(self, sql: str, *args: Any) -> dict[str, Any]:
        row = await self.fetchrow(sql, *args)
        if row is None:
            raise KeyError("row_not_found")
        return row

    async def close(self) -> None:
        # Connections are per-acquire and closed automatically.
        return


class _SQLiteConn:
    def __init__(self, raw: Any, owner: SQLitePool):
        self._raw = raw
        self._owner = owner

    async def execute(self, sql: str, *args: Any) -> str:
        stmt, vals = self._owner._rewrite_sql(sql, args)
        cur = await self._raw.execute(stmt, vals)
        rc = cur.rowcount if getattr(cur, "rowcount", None) is not None else -1
        return f"UPDATE {max(rc, 0)}"

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        stmt, vals = self._owner._rewrite_sql(sql, args)
        cur = await self._raw.execute(stmt, vals)
        rows = await cur.fetchall()
        return [_row_to_dict(r) for r in rows or []]

    async def fetchrow(self, sql: str, *args: Any) -> Optional[dict[str, Any]]:
        stmt, vals = self._owner._rewrite_sql(sql, args)
        cur = await self._raw.execute(stmt, vals)
        row = await cur.fetchone()
        return _row_to_dict(row) if row is not None else None

    @asynccontextmanager
    async def transaction(self):
        if getattr(self._raw, "in_transaction", False):
            await self._raw.commit()
        await self._raw.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except Exception:
            try:
                await self._raw.rollback()
            except Exception as exc:
                biz.warn_once(
                    "⚠️ SQLite 事务回滚失败：已忽略并保留原始业务异常。建议：检查 SQLite 连接状态与事务边界。",
                    exc=exc,
                )
            raise
        else:
            await self._raw.commit()


class _PoolFacade:
    def __init__(self, owner: SQLitePool):
        self._owner = owner

    @asynccontextmanager
    async def acquire(self):
        raw = await _open_connection(self._owner.db_path, self._owner.public_db_path)
        conn = _SQLiteConn(raw, self._owner)
        try:
            yield conn
        finally:
            await _close_connection(raw)

    async def close(self) -> None:
        return


async def _open_connection(db_path: str, public_db_path: str):
    if aiosqlite is None:  # pragma: no cover
        raise SQLiteUnavailable("未安装 aiosqlite：无法连接 SQLite")

    # 打开过程放进单独的任务、挡住调用方的取消：停服取消 worker / reaper 循环时，aiosqlite 线程里的 SQL 还在跑，
    # 直接丢下连接的话线程永远不退出（不是守护线程），SQL 跑完还会回调已经关闭的事件循环（RuntimeError: Event loop is closed）。
    opening = asyncio.ensure_future(_open_configured_connection(db_path, public_db_path))
    try:
        return await asyncio.shield(opening)
    except asyncio.CancelledError:
        await _close_abandoned_open(opening)
        raise


async def _wait_despite_cancellation(fut: "asyncio.Future[Any]") -> Optional[asyncio.CancelledError]:
    """等 fut 做完，期间被取消也接着等（同 netdisk_rapid 持久化存储）；返回等待中收到的取消，由调用方抛出。"""
    received: Optional[asyncio.CancelledError] = None
    while not fut.done():
        try:
            await asyncio.wait({fut})
        except asyncio.CancelledError as exc:
            received = exc
    return received


async def _close_connection(raw: Any) -> None:
    """关闭连接并等线程退出。期间被取消也先关完再抛取消：半路丢下的话，线程跑完关闭会回调已经关掉的事件循环。"""
    closing = asyncio.ensure_future(close_aiosqlite_connection(raw))
    cancelled = await _wait_despite_cancellation(closing)
    if cancelled is None:
        closing.result()
        return
    if not closing.cancelled() and closing.exception() is not None:
        biz.warn_once(
            "⚠️ 任务取消时关闭 SQLite 连接失败：已忽略，取消照常进行。建议：检查 SQLite 连接关闭链路，连接线程可能残留。",
            exc=closing.exception(),
        )
    raise cancelled


async def _close_abandoned_open(opening: "asyncio.Future[Any]") -> None:
    """调用方已被取消：等打开过程结束（期间再被取消也等），把打开好的连接关掉；取消由调用方接着抛。"""
    await _wait_despite_cancellation(opening)
    if opening.cancelled() or opening.exception() is not None:
        # 打开失败或打开任务本身被取消时，_open_configured_connection 已经关掉了连接
        return
    await _close_after_failed_open(opening.result(), stage="cancelled")


async def _close_after_failed_open(raw: Any, *, stage: str) -> None:
    """关掉没能交给调用方的连接；关闭失败只记告警，不盖掉原来的错误或取消。"""
    try:
        await _close_connection(raw)
    except Exception as exc:
        if stage == "capability_probe":
            biz.warn_once(
                "⚠️ SQLite 能力探针失败后的连接清理失败：已忽略并保留原始能力错误。建议：检查 SQLite 连接关闭链路。",
                exc=exc,
            )
        elif stage == "cancelled":
            biz.warn_once(
                "⚠️ SQLite 连接打开途中被取消，关闭刚打开的连接失败：已忽略，取消照常进行。建议：检查 SQLite 连接关闭链路，连接线程可能残留。",
                exc=exc,
            )
        else:
            biz.warn_once(
                "⚠️ SQLite 连接初始化失败后关闭连接也失败：已忽略并保留原始错误。建议：检查 SQLite 连接关闭链路，连接线程可能残留。",
                exc=exc,
            )


async def _open_configured_connection(db_path: str, public_db_path: str):
    # Use an in-memory main DB; persistent data is in attached crawler/public DBs.
    raw = await aiosqlite.connect(":memory:")
    stage = "setup"
    try:
        await _prepare_connection(raw, db_path, public_db_path)
        stage = "capability_probe"
        await _probe_sqlite_capabilities(raw)
    except BaseException:
        # 中途失败（含被取消）都要关掉连接：关闭会等线程里正在跑的 SQL 结束，线程随后退出
        await _close_after_failed_open(raw, stage=stage)
        raise
    return raw


async def _prepare_connection(raw: Any, db_path: str, public_db_path: str) -> None:
    raw.row_factory = aiosqlite.Row

    await raw.execute("PRAGMA busy_timeout=5000")
    await raw.execute("PRAGMA foreign_keys=ON")

    await raw.execute("ATTACH DATABASE ? AS crawler", (db_path,))
    await raw.execute("ATTACH DATABASE ? AS public", (public_db_path,))

    # Per-db pragmas
    try:
        await raw.execute("PRAGMA crawler.journal_mode=WAL")
        await raw.execute("PRAGMA crawler.synchronous=NORMAL")
        await raw.execute("PRAGMA public.journal_mode=WAL")
        await raw.execute("PRAGMA public.synchronous=NORMAL")
    except Exception as exc:
        # Keep startup tolerant on filesystems that can't enable WAL.
        biz.warn_once(
            "⚠️ SQLite WAL PRAGMA 设置失败：已降级继续（不影响基础可用性）。建议：检查文件系统/SQLite 特性支持。",
            key=f"sqlite_open:wal_pragma:{_exc_reason(exc)}",
            设置阶段="wal_pragma",
            失败原因=_exc_reason(exc),
            exc=exc,
        )

    # Helper UDF for regexp-like checks when needed.
    def _regexp(pattern: str, value: Any) -> int:
        if value is None:
            return 0
        try:
            return 1 if re.search(str(pattern or ""), str(value)) else 0
        except Exception:
            return 0

    await raw.create_function("regexp", 2, _regexp)


async def _probe_sqlite_capabilities(raw: Any) -> None:
    """运行时 SQLite 不满足要求就中止打开；连接由 _open_configured_connection 关掉。"""
    try:
        await _ensure_sqlite_capabilities(raw)
    except Exception as exc:
        biz.warn_once(
            "⚠️ SQLite 能力探针失败：运行时 SQLite 不满足 crawler 存储要求，已关闭连接并中止启动。建议：升级 SQLite 或切换支持 JSON1/RETURNING 的运行环境。",
            key=f"sqlite_open:capability_probe:{_exc_reason(exc)}",
            设置阶段="capability_probe",
            失败原因=_exc_reason(exc),
            exc=exc,
        )
        raise


def _resolve_public_db_path(db_path: str) -> str:
    explicit = str(os.getenv("CRAWLER_PUBLIC_DB_PATH", "") or "").strip()
    if explicit:
        return explicit
    p = Path(db_path)
    return str((p.parent / "public.db").resolve())


def _parse_sqlite_version(raw_version: str) -> tuple[int, int, int]:
    parts: list[int] = []
    for p in str(raw_version or "").split(".")[:3]:
        try:
            parts.append(int(p))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


async def _ensure_sqlite_capabilities(raw: Any) -> None:
    # 1) RETURNING support requires SQLite >= 3.35
    ver_cur = await raw.execute("SELECT sqlite_version()")
    ver_row = await ver_cur.fetchone()
    sqlite_ver = str(ver_row[0] if ver_row else "")
    if _parse_sqlite_version(sqlite_ver) < (3, 35, 0):
        raise SQLiteUnavailable(f"SQLite 版本过低：{sqlite_ver}（需 >= 3.35.0 才支持 RETURNING）")

    # 2) JSON1 functions must be available.
    try:
        json_cur = await raw.execute("SELECT json_valid('{\"ok\":1}')")
        json_row = await json_cur.fetchone()
        if not json_row or int(json_row[0] or 0) != 1:
            raise SQLiteUnavailable("SQLite JSON1 扩展不可用（json_valid 检查失败）")
    except SQLiteUnavailable:
        raise
    except Exception as e:
        raise SQLiteUnavailable("SQLite JSON1 扩展不可用（json_valid 不可执行）") from e

    # 3) Runtime syntax check for RETURNING.
    try:
        await raw.execute("CREATE TEMP TABLE __codex_returning_probe (x INTEGER)")
        ret_cur = await raw.execute("INSERT INTO __codex_returning_probe(x) VALUES (1) RETURNING x")
        ret_row = await ret_cur.fetchone()
        if not ret_row or int(ret_row[0] or 0) != 1:
            raise SQLiteUnavailable("SQLite RETURNING 语义检查失败")
    except SQLiteUnavailable:
        raise
    except Exception as e:
        raise SQLiteUnavailable("SQLite 不支持 RETURNING 语法（INSERT ... RETURNING 执行失败）") from e
    finally:
        try:
            await raw.execute("DROP TABLE IF EXISTS __codex_returning_probe")
        except Exception as exc:
            biz.warn_once(
                "⚠️ SQLite RETURNING 探针清理失败：已忽略（不影响探测结果）。建议：检查临时表清理权限/连接状态。",
                exc=exc,
            )


async def create_sqlite_pool(db_path: str, *, min_size: int = 1, max_size: int = 10) -> SQLitePool:
    # min_size/max_size are accepted for compatibility with old call sites.
    _ = (min_size, max_size)
    path = str(db_path or "").strip()
    if not path:
        raise SQLiteUnavailable("未配置 CRAWLER_DB_PATH：无法连接 SQLite")

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.touch(exist_ok=True)

    public_path = Path(_resolve_public_db_path(path))
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.touch(exist_ok=True)

    pool = SQLitePool(db_path=str(p), public_db_path=str(public_path), pool=None)
    pool.pool = _PoolFacade(pool)
    return pool


async def run_ddl(pool: SQLitePool, ddl_path: str | Path) -> None:
    path = Path(ddl_path)
    sql = path.read_text(encoding="utf-8")
    async with pool.pool.acquire() as conn:
        await conn._raw.executescript(sql)
        await conn._raw.commit()


def _row_to_dict(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if isinstance(row, dict):
        out0 = dict(row)
        return {k: _coerce_value(k, v) for k, v in out0.items()}
    try:
        out = {k: row[k] for k in row.keys()}  # aiosqlite.Row
        return {k: _coerce_value(k, v) for k, v in out.items()}
    except Exception:
        try:
            out1 = dict(row)
            return {k: _coerce_value(k, v) for k, v in out1.items()}
        except Exception:
            return {}


def _coerce_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    k = str(key or "").lower()
    if (
        k.endswith("_at")
        or "time" in k
        or k
        in {
            "run_after",
            "scheduled_for",
            "started_at",
            "finished_at",
            "next_poll_at",
            "last_polled_at",
            "submitted_at",
            "notified_at",
            "last_seen_updated_at",
        }
    ):
        s = value.strip()
        if not s:
            return value
        try:
            if " " in s and "T" not in s:
                s = s.replace(" ", "T")
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return value
    return value


def _is_mutating_sql(sql: str) -> bool:
    s = str(sql or "").lstrip().lower()
    return s.startswith("insert") or s.startswith("update") or s.startswith("delete") or s.startswith("replace")


def _strip_update_aliases(sql: str) -> str:
    """Convert `UPDATE table t SET ... RETURNING t.*` into SQLite-friendly form."""
    out = str(sql or "")
    while True:
        m = _UPDATE_ALIAS_RE.search(out)
        if not m:
            break
        table_name = m.group(1)
        alias = m.group(2)
        out = out[: m.start()] + f"UPDATE {table_name} SET" + out[m.end() :]
        out = re.sub(rf"\bRETURNING\s+{re.escape(alias)}\.\*", "RETURNING *", out, flags=re.IGNORECASE)
        # Keep target-table qualification to avoid ambiguous-column errors in UPDATE ... FROM.
        out = re.sub(rf"\b{re.escape(alias)}\.", f"{table_name}.", out)
    return out
