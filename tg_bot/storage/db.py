"""SQLite DB helpers for tg_bot.

P1-4 refactor: split very large tg_bot/storage.py into smaller modules.
All public APIs are still re-exported by tg_bot.storage for backward compatibility.

P5 refactor: 使用连接池管理数据库连接，提高并发性能和资源利用率。
"""

from __future__ import annotations

import os
import random
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from core.data_paths import resolve_file_with_data_fallback
from core.db.pool_config import PoolConfig
from core.db.pool_manager import get_sync_pool, remove_sync_pool
from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout

biz = get_biz_logger(__name__)

# 向后兼容：保留 logger 别名供外部模块使用
logger = biz


def _secure_sqlite_files(db_path: str) -> None:
    """Best-effort chmod(0600) for sqlite db and its sidecar files.

    SQLite may create `-wal` / `-shm` / `-journal` files. If the filesystem umask
    is permissive, these may become world-readable. We tighten them to 0600 to
    reduce accidental secret/config leakage (best-effort; failures are ignored).
    """
    try:
        for suf in ("", "-wal", "-shm", "-journal"):
            p = str(db_path) + suf
            if os.path.exists(p):
                try:
                    os.chmod(p, 0o600)
                except OSError as e:
                    biz.detail(
                        "ℹ️ 数据库文件权限设置失败：无法将文件权限修改为 0600。"
                        "可能原因：文件系统不支持权限设置或当前用户权限不足。"
                        "影响：数据库文件可能被其他用户读取，存在安全风险",
                        路径=p,
                        错误=str(e),
                    )
    except OSError as e:
        biz.detail(
            "ℹ️ 数据库文件安全加固失败：无法遍历数据库相关文件。可能原因：目录不存在或权限不足。影响：数据库文件权限可能不安全",
            数据库路径=db_path,
            错误=str(e),
        )


# NOTE: do not freeze DB path at import time; allow env overrides at runtime.
def _db_path() -> str:
    """SQLite DB path for tg_bot storage.

    Resolution: Settings (ENV > .env > DEFAULT).
    """
    configured = "/data/tg_bot.db"
    try:
        s = get_settings()
        v = str(getattr(s, "TG_BOT_DB_PATH", "") or "").strip()
        configured = v or configured
    except (AttributeError, TypeError, ValueError) as e:
        biz.detail(
            "ℹ️ 获取数据库路径配置失败：无法读取 TG_BOT_DB_PATH 设置，将使用默认路径。"
            "可能原因：配置未初始化或环境变量格式错误。"
            "影响：使用默认路径 /data/tg_bot.db",
            错误=str(e),
        )
    resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name="tg_bot.db")
    if used_fallback:
        biz.warn_once(
            "⚠️ tg_bot 数据库路径不可写：已自动回退到可写目录。",
            key=f"tg_bot_db_path_fallback:{configured}",
            count_repeats=False,
            原路径=str(configured),
            备用路径=str(resolved),
            建议="如需固定数据库路径，请将 TG_BOT_DB_PATH 设置为可写位置。",
        )
    return str(resolved)


def _get_pool():
    """获取 tg_bot 数据库连接池"""
    db_path = _db_path()

    # 确保目录存在
    try:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        biz.detail(
            "ℹ️ 创建数据库目录失败：无法创建数据库文件所在目录。可能原因：磁盘空间不足、权限不足或路径无效。影响：数据库连接可能失败",
            数据库路径=db_path,
            错误=str(e),
        )

    # 使用自定义配置
    config = PoolConfig(
        min_size=2,
        max_size=20,  # 增加以支持并发（notifier + hotlist + 其他）
        max_idle_time=300.0,
        connection_timeout=get_timeout(TimeoutCategory.DB_CONNECT),
    )

    pool = get_sync_pool(db_path, config)

    # 首次获取池时设置文件权限
    _secure_sqlite_files(db_path)

    return pool


def _conn() -> sqlite3.Connection:
    """获取数据库连接（从连接池）

    注意：此函数返回的连接需要手动释放回池。
    推荐使用 _get_pool().connection() 上下文管理器。
    """
    return _get_pool().acquire()


def _release_conn(conn: sqlite3.Connection) -> None:
    """释放连接回池（而不是关闭）

    统一的连接释放函数，供所有表模块使用。
    如果释放失败，会尝试关闭连接作为降级处理。
    """
    try:
        pool = _get_pool()
        pool.release(conn)
    except Exception:
        try:
            conn.close()
        except Exception:
            biz.warn_once(
                "⚠️ 已忽略异常并继续执行：_release_conn 内部发生异常，已降级继续（不影响主流程）。"
                "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
                key="ignored:_release_conn",
                site="_release_conn",
                exc_info=True,
            )
            pass


def close_db() -> None:
    """关闭 tg_bot 数据库连接池

    应在应用关闭时调用。
    """
    db_path = _db_path()
    if remove_sync_pool(db_path, close=True, timeout=get_timeout(TimeoutCategory.DB_CONNECT)):
        biz.ok("✅ Telegram 机器人数据库连接池已关闭：所有连接已释放。无需操作。", 数据库路径=db_path)


_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False
_DB_INITIALIZED_FOR = ""


def _is_locked_error(e: Exception) -> bool:
    msg = str(e or "").lower()
    return ("database is locked" in msg) or ("database is busy" in msg) or ("locked" in msg)


def _with_retry(work: Callable[[sqlite3.Connection], Any], *, retries: int = get_retry_config(RetryCategory.DB_DEFAULT).max_retries) -> Any:
    """Execute a DB unit-of-work with best-effort retry on SQLITE_BUSY/locked.

    使用连接池获取连接，自动处理连接的获取和释放。
    """
    last: Optional[Exception] = None
    tries = max(1, int(retries or 1))
    pool = _get_pool()

    for attempt in range(tries):
        try:
            with pool.connection() as c:
                res = work(c)
                return res
        except sqlite3.OperationalError as e:
            last = e
            if _is_locked_error(e) and attempt < (tries - 1):
                # small jittered backoff
                base = 0.02 * (2**attempt)
                time.sleep(base + random.random() * 0.05)
                continue
            raise
    if last:
        raise last
    return None
