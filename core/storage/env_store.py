from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Iterable, Optional

from core.env_secrets import EnvSecretError, key_path_for, seal_env_changes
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


EnvChangesFn = Callable[[Dict[str, str]], Optional[Dict[str, Optional[str]]]]


def update_env_file(
    changes: Dict[str, Optional[str]],
    *,
    remove: Iterable[str] | None = None,
    verify: bool = True,
    seal_secrets: bool = True,
    raise_secret_errors: bool = False,
) -> bool:
    """Update /data/.env atomically-ish.

    seal_secrets=True（默认）时，密钥类配置（core.env_secrets.SEALED_ENV_KEYS）的明文写成密文；只有解密工具传 False。
    密钥丢了而 .env 里还有密文依赖它时不写文件：默认记警告、返回 False（后台写入方只看返回值）；
    raise_secret_errors=True 时抛 EnvSecretError，配置页保存据此显示原因。
    """
    remove_items = list(remove or [])
    return _locked_update(
        lambda _cur: dict(changes),
        remove=remove_items,
        verify=verify,
        seal_secrets=seal_secrets,
        raise_secret_errors=raise_secret_errors,
    )


def transform_env_file(compute: EnvChangesFn, *, verify: bool = True, seal_secrets: bool = True) -> bool:
    """在 .env 的锁里读出当前内容交给 compute，按它返回的改动写回；返回 None 表示不写。

    读和写在同一把锁里：中间不会有别人写入、又被这次的旧数据覆盖（解密工具用）。
    compute 抛 OSError、RuntimeError、ConfigurationError 时和写入失败一样记警告、返回 False；抛别的异常（含 EnvSecretError）原样往外抛。两种情况都不改 .env。
    """
    return _locked_update(compute, remove=[], verify=verify, seal_secrets=seal_secrets, raise_secret_errors=True)


def _locked_update(
    compute: EnvChangesFn,
    *,
    remove: list[str],
    verify: bool,
    seal_secrets: bool,
    raise_secret_errors: bool,
) -> bool:
    from core.storage.fs import dump_env_file, load_env_file

    path = env_path()
    lock_path = path.parent / (path.name + ".lock")

    with _file_lock(lock_path):
        old: Dict[str, str] | None = None
        try:
            cur = load_env_file(path)
            old = dict(cur)
            changes = compute(dict(cur))
            if changes is None:
                return False
            if seal_secrets:
                changes = seal_env_changes(changes, current=cur, remove=remove, key_file=key_path_for(path), env_file=path)
            _apply_env_removals(cur, remove)
            _apply_env_changes(cur, changes)
            dump_env_file(path, cur)
            if verify:
                _verify_env_update(path, changes, remove)
            return True
        except EnvSecretError as e:
            # 还没写文件，不用回滚
            if raise_secret_errors:
                raise
            _warn_secret_write_refused(path, e)
            return False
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


def _warn_secret_write_refused(path: Path, exc: EnvSecretError) -> None:
    biz.warn(
        f"⚠️ 写入 .env 已取消：{exc}",
        文件=str(path),
        原因=type(exc).__name__,
    )


def update_env_local(
    changes: Dict[str, Optional[str]],
    *,
    remove: Iterable[str] | None = None,
    verify: bool = True,
) -> bool:
    """Backward-compatible wrapper. Prefer update_env_file()."""
    return update_env_file(changes, remove=remove, verify=verify)
