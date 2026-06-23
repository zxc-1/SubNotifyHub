from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any, AsyncGenerator, Optional, TypeAlias

from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.db.pool_config import PoolConfig
from core.exceptions.base import ConfigurationError, DatabaseError
from core.logging import get_biz_logger
from settings import timeouts

"""
异步 SQLite 连接池

基于 aiosqlite 的异步连接池实现，支持连接复用、健康检查和优雅关闭。
"""


try:
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore

if TYPE_CHECKING:
    import aiosqlite as _aiosqlite

    AioSqliteConnection: TypeAlias = _aiosqlite.Connection
else:
    AioSqliteConnection: TypeAlias = Any


biz = get_biz_logger("core.db.async_pool")


class AsyncConnectionPool:
    """异步 SQLite 连接池"""

    def __init__(self, db_path: str, config: Optional[PoolConfig] = None):
        """初始化连接池

        Args:
            db_path: 数据库文件路径
            config: 连接池配置，None 时使用默认配置
        """
        if aiosqlite is None:  # pragma: no cover
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用异步连接池。请安装 requirements 中的 aiosqlite，或避免调用 get_async_pool().")
        self._db_path = db_path
        self._config = config or PoolConfig()
        self._pool: asyncio.Queue[tuple[AioSqliteConnection, float]] = asyncio.Queue()
        self._lock = asyncio.Lock()
        self._init_lock = asyncio.Lock()
        self._active_count = 0
        self._in_use: set[int] = set()
        self._total_created = 0
        self._total_reused = 0
        self._closed = False
        self._initialized = False

    async def _ensure_initialized(self) -> None:
        """确保池已初始化（预创建最小连接数）"""
        if self._initialized:
            return

        async with self._init_lock:
            if self._initialized:
                return

            # 预创建最小连接数
            for _ in range(self._config.min_size):
                conn = await self._create_connection()
                await self._pool.put((conn, time.time()))

            self._initialized = True
            biz.detail(
                f"异步连接池已初始化：{self._db_path}，预创建 {self._config.min_size} 个连接",
                db_path=self._db_path,
                min_size=self._config.min_size,
                max_size=self._config.max_size,
            )

    async def _create_connection(self) -> AioSqliteConnection:
        """创建新连接"""
        if aiosqlite is None:
            raise ConfigurationError("aiosqlite 未安装")
        conn = await aiosqlite.connect(self._db_path)
        # 设置 pragmas
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        await conn.execute(f"PRAGMA busy_timeout={timeouts.get_db_busy_timeout_ms()};")

        # Do not acquire self._lock here: _ensure_initialized() creates the
        # minimum idle connections while holding that lock. asyncio locks are
        # not re-entrant, and the increment itself contains no await point.
        self._total_created += 1

        biz.detail(
            f"创建新异步数据库连接：{self._db_path}，累计已创建 {self._total_created} 个",
            db_path=self._db_path,
            total_created=self._total_created,
        )
        return conn

    async def _is_healthy(self, conn: AioSqliteConnection) -> bool:
        """检查连接是否健康"""
        try:
            await conn.execute("SELECT 1")
            return True
        except Exception as e:
            biz.detail(f"异步连接健康检查失败：{e}")
            return False

    async def acquire(self, timeout: Optional[float] = None) -> AioSqliteConnection:  # noqa: C901  # modularity: ignore
        """
        获取连接

        Args:
            timeout: 等待超时时间（秒），None 时使用配置的 connection_timeout

        Returns:
            数据库连接

        Raises:
            RuntimeError: 池已关闭或等待超时
        """
        if self._closed:
            raise ConfigurationError("Pool is closed")

        await self._ensure_initialized()

        wait_timeout = timeout if timeout is not None else self._config.connection_timeout
        deadline = time.time() + wait_timeout

        while True:
            # 尝试从池中获取
            while True:
                try:
                    conn, created_at = self._pool.get_nowait()
                    # 检查是否过期
                    if time.time() - created_at > self._config.max_idle_time:
                        biz.detail("异步连接已过期，关闭并丢弃")
                        try:
                            await close_aiosqlite_connection(conn)
                        except (RuntimeError, ValueError, OSError):
                            pass
                        continue
                    # 健康检查
                    if not await self._is_healthy(conn):
                        biz.detail("异步连接健康检查失败，关闭并丢弃")
                        try:
                            await close_aiosqlite_connection(conn)
                        except (RuntimeError, ValueError, OSError):
                            pass
                        continue
                    async with self._lock:
                        self._active_count += 1
                        self._total_reused += 1
                        self._in_use.add(id(conn))
                    return conn
                except asyncio.QueueEmpty:
                    break

            # 尝试创建新连接
            can_create = False
            async with self._lock:
                if self._active_count < self._config.max_size:
                    # 预留位置
                    self._active_count += 1
                    can_create = True

            if can_create:
                try:
                    conn = await self._create_connection()
                    async with self._lock:
                        self._in_use.add(id(conn))
                    return conn
                except Exception:
                    async with self._lock:
                        self._active_count -= 1
                    raise

            # 池已满，检查是否超时
            remaining = deadline - time.time()
            if remaining <= 0:
                biz.warn(
                    f"异步连接池已耗尽且等待超时：当前活跃 {self._active_count}/{self._config.max_size}，等待 {wait_timeout} 秒后仍无可用连接。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    active=self._active_count,
                    max_size=self._config.max_size,
                    db_path=self._db_path,
                    timeout=wait_timeout,
                )
                raise DatabaseError(f"Pool exhausted: {self._active_count}/{self._config.max_size} (timeout={wait_timeout}s)")

            # 等待连接释放（最多等待 0.1 秒或剩余时间）
            wait_time = min(0.1, remaining)
            try:
                conn, created_at = await asyncio.wait_for(self._pool.get(), timeout=wait_time)
                # 检查连接有效性
                if time.time() - created_at > self._config.max_idle_time:
                    try:
                        await close_aiosqlite_connection(conn)
                    except (RuntimeError, ValueError, OSError):
                        pass
                    continue
                if not await self._is_healthy(conn):
                    try:
                        await close_aiosqlite_connection(conn)
                    except (RuntimeError, ValueError, OSError):
                        pass
                    continue
                async with self._lock:
                    self._active_count += 1
                    self._total_reused += 1
                    self._in_use.add(id(conn))
                return conn
            except asyncio.TimeoutError:
                # 继续循环等待
                continue

    async def release(self, conn: AioSqliteConnection, *, discard: bool = False) -> None:
        """
        释放连接回池

        Args:
            conn: 要释放的连接
            discard: 是否丢弃连接（不放回池中）
        """
        cid = id(conn)
        async with self._lock:
            if cid not in self._in_use:
                # Avoid corrupting pool counters / duplicating connections.
                try:
                    biz.warn(
                        "⚠️ 连接释放异常：连接不在使用中（可能重复释放或外部连接）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        db_path=self._db_path,
                        active=self._active_count,
                    )
                except Exception as e:
                    from core.suppress import suppress

                    suppress(site="async_pool:release:not_in_use", exc=e, logger=biz, fallback=None)
                try:
                    await close_aiosqlite_connection(conn)
                except (RuntimeError, ValueError, OSError):
                    pass
                return
            self._in_use.discard(cid)
            self._active_count = max(0, self._active_count - 1)

        if discard or self._closed:
            try:
                await close_aiosqlite_connection(conn)
            except (RuntimeError, ValueError, OSError):
                pass
            return

        # 检查池是否已满
        if self._pool.qsize() >= self._config.max_size:
            try:
                await close_aiosqlite_connection(conn)
            except (RuntimeError, ValueError, OSError):
                pass
            return

        await self._pool.put((conn, time.time()))

    @asynccontextmanager
    async def connection(self, *, auto_commit: bool = True) -> AsyncGenerator[AioSqliteConnection, None]:
        """
        异步上下文管理器获取连接

        Args:
            auto_commit: 是否在正常退出时自动提交事务

        Yields:
            数据库连接

        Example:
            async with pool.connection() as conn:
                await conn.execute("INSERT INTO ...")
        """
        conn = await self.acquire()
        discard = False
        try:
            yield conn
            if auto_commit:
                await conn.commit()
        except Exception:
            try:
                await conn.rollback()
            except (RuntimeError, ValueError, OSError):
                pass
            discard = True
            raise
        finally:
            await self.release(conn, discard=discard)

    async def close(self, timeout: float = 5.0) -> None:
        """
        关闭连接池

        Args:
            timeout: 等待活跃连接释放的超时时间（秒）
        """
        self._closed = True
        deadline = time.time() + timeout

        # 等待活跃连接释放
        while self._active_count > 0 and time.time() < deadline:
            await asyncio.sleep(0.1)

        if self._active_count > 0:
            biz.warn(
                f"关闭异步连接池时仍有 {self._active_count} 个活跃连接未释放，可能存在连接泄漏：详情见字段。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                active=self._active_count,
                db_path=self._db_path,
            )

        # 关闭池中所有连接
        closed_count = 0
        while True:
            try:
                conn, _ = self._pool.get_nowait()
                try:
                    await close_aiosqlite_connection(conn)
                    closed_count += 1
                except (RuntimeError, ValueError, OSError):
                    pass
            except asyncio.QueueEmpty:
                break

        biz.detail(
            f"异步连接池已关闭：{self._db_path}，共关闭 {closed_count} 个空闲连接",
            closed_connections=closed_count,
            db_path=self._db_path,
        )

    @property
    def stats(self) -> dict[str, Any]:
        """获取池统计信息"""
        return {
            "active": self._active_count,
            "idle": self._pool.qsize(),
            "total_created": self._total_created,
            "total_reused": self._total_reused,
            "db_path": self._db_path,
        }

    @property
    def is_closed(self) -> bool:
        """池是否已关闭"""
        return self._closed
