from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from core.preflight_helpers import path_writable
from core.runtime_env import get_data_fallback_root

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


def data_fallback_labels(label_to_path: dict[str, Path]) -> list[str]:
    """返回落在 DATA_FALLBACK_ROOT 里的存储项（按传入顺序）。

    容器里配置在 /data 下的路径写不了时，运行时静默兜底到 DATA_FALLBACK_ROOT（默认在容器 /tmp，重建即丢）。
    兜底路径本身可写，逐项可写检查发现不了，所以单独报。从仓库跑时兜底是有意的，不算。
    """
    if running_from_project_repo():
        return []
    root = str(get_data_fallback_root())
    return [label for label, path in label_to_path.items() if _is_path_under(Path(path), root)]
