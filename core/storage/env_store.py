from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterable, Optional

from core.env_secrets import key_path_for, seal_env_changes
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.runtime_env import get_env_path
from core.storage.file_lock import file_lock

"""Atomic, cross-module updates for .env.

Historically multiple modules performed: load -> modify -> dump on /data/.env
without a shared lock, causing lost updates under concurrency.

This module provides a single, lock-protected entrypoint.
"""


biz = get_biz_logger(__name__)


@contextmanager
def _file_lock(lock_path: Path, *, timeout_sec: float = 10.0):
    """Backward-compatible alias for :func:`core.storage.file_lock.file_lock`."""
    with file_lock(lock_path, timeout_sec=timeout_sec):
        yield


def env_path() -> Path:
    """Path to the single supported dotenv file (.env).

    Scheme A: ENV > .env > DEFAULT
    """
    return get_env_path()


def env_local_path() -> Path:
    """Backward-compatible alias for older code paths.

    Deprecated: scheme A ignores .env.local.
    """
    return env_path()


def _apply_env_removals(cur: Dict[str, str], remove: Iterable[str] | None) -> None:
    for key in remove or []:
        normalized = str(key or "").strip()
        if normalized:
            cur.pop(normalized, None)


def _apply_env_changes(cur: Dict[str, str], changes: Dict[str, Optional[str]]) -> None:
    for key, value in (changes or {}).items():
        normalized = str(key or "").strip()
        if not normalized:
            continue
        if value is None:
            cur.pop(normalized, None)
        else:
            cur[normalized] = str(value)


def _verify_env_removals(chk: Dict[str, str], remove: Iterable[str] | None) -> None:
    for key in remove or []:
        normalized = str(key or "").strip()
        if normalized and normalized in chk:
            raise ConfigurationError("env verify failed: remove")


def _verify_env_changes(chk: Dict[str, str], changes: Dict[str, Optional[str]]) -> None:
    for key, value in (changes or {}).items():
        normalized = str(key or "").strip()
        if not normalized:
            continue
        if value is None and normalized in chk:
            raise ConfigurationError("env verify failed: delete")
        if value is not None and str(chk.get(normalized) or "") != str(value):
            raise ConfigurationError("env verify failed: set")


def _verify_env_update(path: Path, changes: Dict[str, Optional[str]], remove: Iterable[str] | None) -> None:
    from core.storage.fs import load_env_file

    chk = load_env_file(path)
    _verify_env_removals(chk, remove)
    _verify_env_changes(chk, changes)


def _warn_env_update_failed(path: Path, exc: Exception) -> None:
    biz.warn(
        "⚠️ 环境变量更新失败（已回滚）：文件写入或验证失败。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        文件=str(path),
        原因=type(exc).__name__,
        exc=exc,
    )


def _rollback_env_file(path: Path, old: Dict[str, str] | None) -> None:
    if old is None:
        return
    from core.storage.fs import dump_env_file

    try:
        dump_env_file(path, old)
    except (OSError, PermissionError) as rollback_err:
        biz.warn(
            "⚠️ 环境变量回滚失败：无法恢复原始内容。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件=str(path),
            原因=type(rollback_err).__name__,
        )


def update_env_file(
    changes: Dict[str, Optional[str]],
    *,
    remove: Iterable[str] | None = None,
    verify: bool = True,
    seal_secrets: bool = True,
) -> bool:
    """Update /data/.env atomically-ish.

    seal_secrets=True（默认）时，账号密码（core.env_secrets.SEALED_ENV_KEYS）的明文写成密文；
    只有解密工具传 False。密钥丢了而 .env 里还有密文依赖它时抛 EnvSecretError，不写文件。
    """
    from core.storage.fs import dump_env_file, load_env_file

    path = env_path()
    lock_path = path.parent / (path.name + ".lock")
    remove_items = list(remove or [])

    with _file_lock(lock_path):
        old: Dict[str, str] | None = None
        try:
            cur = load_env_file(path)
            old = dict(cur)
            if seal_secrets:
                changes = seal_env_changes(changes, current=cur, remove=remove_items, key_file=key_path_for(path))
            _apply_env_removals(cur, remove_items)
            _apply_env_changes(cur, changes)
            dump_env_file(path, cur)
            if verify:
                _verify_env_update(path, changes, remove_items)
            return True
        except (OSError, PermissionError, RuntimeError, ConfigurationError) as e:
            # Rollback must happen while still holding the lock, otherwise we can clobber
            # another process's successful update.
            biz.warn(
                "⚠️ 环境变量更新失败（已回滚）：文件写入或验证失败。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                文件=str(path),
                原因=type(e).__name__,
                exc=e,
            )
            if old is not None:
                try:
                    dump_env_file(path, old)
                except (OSError, PermissionError) as rollback_err:
                    biz.warn(
                        "⚠️ 环境变量回滚失败：无法恢复原始内容。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        文件=str(path),
                        原因=type(rollback_err).__name__,
                    )
            return False


def update_env_local(
    changes: Dict[str, Optional[str]],
    *,
    remove: Iterable[str] | None = None,
    verify: bool = True,
) -> bool:
    """Backward-compatible wrapper. Prefer update_env_file()."""
    return update_env_file(changes, remove=remove, verify=verify)
