from __future__ import annotations

import logging
import threading
from functools import lru_cache
from pathlib import Path

from core.logging import get_biz_logger
from core.preflight_helpers import path_writable
from core.runtime_env import data_fallback_records, get_data_fallback_root, record_data_fallback, reset_data_fallback_records

biz = get_biz_logger(__name__)

_DEF_MANAGED_PREFIX = "/data"
_PROJECT_LOCAL_MANAGED_PREFIX = "data"


def _is_path_under(path: Path, prefix: str) -> bool:
    if not prefix:
        return False
    try:
        resolved = path.resolve()
        resolved_prefix = Path(prefix).resolve()
        return resolved == resolved_prefix or resolved.is_relative_to(resolved_prefix)
    except AttributeError:
        try:
            resolved = str(path.resolve()).rstrip("/")
            resolved_prefix = str(Path(prefix).resolve()).rstrip("/")
            return resolved == resolved_prefix or resolved.startswith(resolved_prefix + "/")
        except (OSError, RuntimeError, ValueError):
            normalized = str(path).replace("\\", "/").rstrip("/")
            normalized_prefix = str(prefix).replace("\\", "/").rstrip("/")
            return normalized == normalized_prefix or normalized.startswith(normalized_prefix + "/")
    except (OSError, RuntimeError, ValueError):
        normalized = str(path).replace("\\", "/").rstrip("/")
        normalized_prefix = str(prefix).replace("\\", "/").rstrip("/")
        return normalized == normalized_prefix or normalized.startswith(normalized_prefix + "/")


def project_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def running_from_project_repo() -> bool:
    try:
        root = project_repo_root().resolve()
        return Path.cwd().resolve() == root and (root / ".git").exists()
    except (OSError, RuntimeError, ValueError):
        return False


def is_project_local_data_path(path: Path) -> bool:
    raw = str(path).strip()
    if not raw:
        return False
    normalized = raw.replace("\\", "/")
    if normalized == _PROJECT_LOCAL_MANAGED_PREFIX or normalized.startswith(_PROJECT_LOCAL_MANAGED_PREFIX + "/"):
        return True
    try:
        return path.resolve().is_relative_to(project_repo_root() / _PROJECT_LOCAL_MANAGED_PREFIX)
    except AttributeError:
        try:
            resolved = str(path.resolve()).rstrip("/")
            data_root = str((project_repo_root() / _PROJECT_LOCAL_MANAGED_PREFIX).resolve()).rstrip("/")
            return resolved == data_root or resolved.startswith(data_root + "/")
        except (OSError, RuntimeError, ValueError):
            return False
    except (OSError, RuntimeError, ValueError):
        return False


def _should_force_local_debug_fallback(path: Path, managed_prefix: str) -> bool:
    if not running_from_project_repo():
        return False
    if managed_prefix and _is_path_under(path, managed_prefix):
        return True
    return is_project_local_data_path(path)


def _path_writable_checked(path: Path, *, is_dir: bool = False) -> bool:
    try:
        return path_writable(path, is_dir=is_dir)
    except TypeError:
        return path_writable(path)


def _resolve_file_path_uncached(raw_path: str, fallback_name: str, managed_prefix: str, is_dir: bool) -> tuple[str, bool]:
    p = Path(raw_path)
    if _should_force_local_debug_fallback(p, managed_prefix):
        fallback = get_data_fallback_root() / fallback_name
        return str(fallback), True
    if not _is_path_under(p, managed_prefix):
        return str(p), False
    if _path_writable_checked(p, is_dir=is_dir):
        return str(p), False
    fallback = get_data_fallback_root() / fallback_name
    report_data_fallback(raw_path, fallback)
    return str(fallback), True


@lru_cache(maxsize=128)
def _resolve_file_path_cached(
    raw_path: str,
    fallback_name: str,
    managed_prefix: str,
    fallback_root_key: str,
    is_dir: bool,
) -> tuple[str, bool]:
    return _resolve_file_path_uncached(raw_path, fallback_name, managed_prefix, is_dir)


def resolve_file_with_data_fallback(
    path: str | Path,
    *,
    fallback_name: str,
    managed_prefix: str = _DEF_MANAGED_PREFIX,
    use_cache: bool = True,
    is_dir: bool = False,
) -> tuple[Path, bool]:
    """Return a writable file path.

    The auto-fallback is applied only when the configured path stays under
    ``managed_prefix`` (default: ``/data``). This keeps explicit custom paths
    fail-fast while rescuing container defaults on read-only hosts.

    Returns: (resolved_path, used_fallback)
    """
    raw = str(path or "").strip() or str(path)
    if use_cache:
        resolved, used_fallback = _resolve_file_path_cached(raw, fallback_name, managed_prefix, str(get_data_fallback_root()), bool(is_dir))
    else:
        resolved, used_fallback = _resolve_file_path_uncached(raw, fallback_name, managed_prefix, bool(is_dir))
    return Path(resolved), bool(used_fallback)


def clear_data_path_cache() -> None:
    _resolve_file_path_cached.cache_clear()


# 已打过告警的 (配置路径, 兜底路径)：每个兜底只打一条，反复解析、反复探活都不重复。
_LOGGED_DATA_FALLBACKS: set[tuple[str, str]] = set()
_LOGGED_DATA_FALLBACKS_LOCK = threading.Lock()


def report_data_fallback(configured: str | Path, fallback: str | Path) -> None:
    """登记一次真实兜底（配置的存储路径写不了、改写到兜底目录），并当场打告警。"""
    record_data_fallback(configured, fallback)
    log_new_data_fallbacks()


def _logging_ready() -> bool:
    # 设置校验器在 init_logging 之前就解析存储路径；那时根 logger 没有 handler，告警走 logging.lastResort，
    # 只剩一行裸文本、路径字段全丢。先不打也不记「已打」，等日志就绪后由启动自检 / 探活补打。
    return logging.getLogger(__name__).hasHandlers()


def log_new_data_fallbacks() -> None:
    """登记表里还没打过日志的兜底各打一条告警（core.runtime_env 不能打日志，它登记的兜底在这里补打）。"""
    if not _logging_ready():
        return
    for configured, fallback in data_fallback_records():
        with _LOGGED_DATA_FALLBACKS_LOCK:
            if (configured, fallback) in _LOGGED_DATA_FALLBACKS:
                continue
            _LOGGED_DATA_FALLBACKS.add((configured, fallback))
        biz.warn(
            "⚠️ 存储落在兜底目录：配置的存储路径不可写，数据改写到兜底目录，重建容器后可能丢失。"
            "建议：检查 /data 卷或该路径是否只读挂载、属主是否为容器内运行用户（uid 1000），或把对应的路径配置改到可写目录。",
            配置路径=configured,
            兜底路径=fallback,
        )


def data_fallback_health_warnings() -> list[str]:
    """/health 与 /readyz 用的兜底告警，每个兜底一条；顺带补打还没打过的日志。"""
    log_new_data_fallbacks()
    return [f"storage_data_fallback: {configured} -> {fallback}" for configured, fallback in data_fallback_records()]


def reset_data_fallback_state() -> None:
    """清空兜底登记、已打日志记录和路径解析缓存（测试用；缓存不清的话命中缓存就不会再登记）。"""
    reset_data_fallback_records()
    with _LOGGED_DATA_FALLBACKS_LOCK:
        _LOGGED_DATA_FALLBACKS.clear()
    clear_data_path_cache()
