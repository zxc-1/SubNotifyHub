"""Process-level runtime configuration.

This module provides access to runtime/process configuration that is NOT
part of the business Settings class. Use this for:

- File paths (data directories, log files, cache locations)
- Process settings (worker counts, debug flags)
- Log configuration (colors, file paths)

**When to use this module:**
    - You need a path to a data file or directory
    - You need process-level settings like worker counts
    - You need log configuration settings

**When NOT to use this module (use Settings instead):**
    - API keys, tokens, secrets
    - Feature flags for business logic
    - Timeouts, retry counts, rate limits
    - External service URLs (Telegram, TMDB, Emby, etc.)

**Boundary with Settings:**
    - Runtime_Env: Process-level, infrastructure concerns
    - Settings: Business-level, application behavior

For business configuration (API keys, feature flags, timeouts),
import get_settings from settings.runtime module instead.

Example usage:
    from core.runtime_env import get_env_path, get_poster_cache_dir

    env_file = get_env_path()
    cache_dir = get_poster_cache_dir()
"""

from __future__ import annotations

import os
from pathlib import Path


def _env_str(key: str, default: str = "") -> str:
    """Read an environment variable as a string.

    Contract: This module MUST ONLY use ``os.getenv`` for config access.
    Do NOT import Settings or helper modules here.
    """

    value = os.getenv(key)
    if value is None:
        return default
    return str(value)


def _env_bool(key: str, default: bool = False) -> bool:
    """Read an environment variable as a boolean.

    Truthy values: 1/true/yes/on
    Falsy values: 0/false/no/off

    Any other non-empty value falls back to ``default`` to keep behavior
    stable and avoid surprising coercions.
    """

    value = os.getenv(key)
    if value is None:
        return default
    v = str(value).strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return default


# Public aliases (kept for internal readability within this module).
# NOTE: Keeping the implementation in this file avoids importing any helper
# modules, which is enforced by contract tests.
env_str = _env_str
env_bool = _env_bool


# =============================================================================
# Path Configuration
# =============================================================================
_DEF_MANAGED_PREFIX = "/data"
_PROJECT_LOCAL_MANAGED_PREFIX = "data"


def _project_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _running_from_project_repo() -> bool:
    try:
        root = _project_repo_root().resolve()
        return Path.cwd().resolve() == root and (root / ".git").exists()
    except (OSError, RuntimeError, ValueError):
        return False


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


def _is_project_local_data_path(path: Path) -> bool:
    raw = str(path).strip()
    if not raw:
        return False
    normalized = raw.replace("\\", "/")
    if normalized == _PROJECT_LOCAL_MANAGED_PREFIX or normalized.startswith(_PROJECT_LOCAL_MANAGED_PREFIX + "/"):
        return True
    try:
        return path.resolve().is_relative_to(_project_repo_root() / _PROJECT_LOCAL_MANAGED_PREFIX)
    except AttributeError:
        try:
            resolved = str(path.resolve()).rstrip("/")
            data_root = str((_project_repo_root() / _PROJECT_LOCAL_MANAGED_PREFIX).resolve()).rstrip("/")
            return resolved == data_root or resolved.startswith(data_root + "/")
        except (OSError, RuntimeError, ValueError):
            return False
    except (OSError, RuntimeError, ValueError):
        return False


def _should_force_local_debug_fallback(path: Path, managed_prefix: str) -> bool:
    if not _running_from_project_repo():
        return False
    if managed_prefix and _is_path_under(path, managed_prefix):
        return True
    return _is_project_local_data_path(path)


def _path_writable(path: Path, *, is_dir: bool = False) -> bool:
    target = path if is_dir else path.parent
    try:
        target.mkdir(parents=True, exist_ok=True)
        test = target / ".__writetest__"
        test.write_text("ok", encoding="utf-8")
        test.unlink(missing_ok=True)
        return True
    except (OSError, PermissionError):
        return False


def _path_writable_checked(path: Path, *, is_dir: bool = False) -> bool:
    try:
        return _path_writable(path, is_dir=is_dir)
    except TypeError:
        return _path_writable(path)


def _resolve_file_with_data_fallback(
    path: str | Path,
    *,
    fallback_name: str,
    managed_prefix: str = _DEF_MANAGED_PREFIX,
    is_dir: bool = False,
) -> Path:
    raw = str(path or "").strip() or str(path)
    p = Path(raw)
    if _should_force_local_debug_fallback(p, managed_prefix):
        return get_data_fallback_root() / fallback_name
    if not _is_path_under(p, managed_prefix):
        return p
    writable = _path_writable_checked(p, is_dir=is_dir)
    if writable:
        return p
    fallback = get_data_fallback_root() / fallback_name
    record_data_fallback(raw, fallback)
    return fallback


def _managed_runtime_path(env_key: str, default_path: str, *, fallback_name: str, is_dir: bool = False) -> Path:
    configured = env_str(env_key, "").strip() or default_path
    return _resolve_file_with_data_fallback(configured, fallback_name=fallback_name, is_dir=is_dir)


# Functions that return file or directory paths for data storage.
# Naming convention: get_*_path() for files, get_*_dir() for directories.


def get_env_path() -> Path:
    """Path to the .env configuration file.

    Returns:
        Path to .env file, defaults to /data/.env
    """
    return _managed_runtime_path("ENV_PATH", "/data/.env", fallback_name=".env")


def get_ui_prefs_path() -> Path:
    """Path to the UI preferences JSON file.

    Returns:
        Path to ui_prefs.json, defaults to /data/ui_prefs.json
    """
    return _managed_runtime_path("UI_PREFS_PATH", "/data/ui_prefs.json", fallback_name="ui_prefs.json")


def get_admin_session_secret_path() -> Path:
    """Path to the admin session secret file.

    Returns:
        Path to session secret file, defaults to /data/.admin_session_secret
    """
    return _managed_runtime_path("ADMIN_SESSION_SECRET_PATH", "/data/.admin_session_secret", fallback_name=".admin_session_secret")


def get_admin_init_password_path() -> Path:
    """Path to the admin initial password file.

    Returns:
        Path to init password file, defaults to /data/.admin_init_password
    """
    return _managed_runtime_path("ADMIN_INIT_PASSWORD_PATH", "/data/.admin_init_password", fallback_name=".admin_init_password")


def get_poster_cache_dir() -> Path:
    """Directory for poster image cache.

    Returns:
        Path to poster cache directory, defaults to /data/poster_cache
    """
    return _managed_runtime_path("POSTER_CACHE_DIR", "/data/poster_cache", fallback_name="poster_cache", is_dir=True)


def get_recent_store_path() -> Path:
    """Path to the recent entries store JSON file.

    Returns:
        Path to recent_entries.json, defaults to /data/recent_entries.json
    """
    return _managed_runtime_path("RECENT_STORE_PATH", "/data/recent_entries.json", fallback_name="recent_entries.json")


def get_data_fallback_root() -> Path:
    """Fallback root directory for data storage when primary is unavailable.

    Returns:
        DATA_FALLBACK_ROOT when set. Otherwise $HOME/.subnotifyhub/dev-data when running
        from the git checkout (same default as `npm run start:dev`; macOS wipes /tmp),
        else /tmp/emby_notifier_data (container images have no .git).
    """
    configured = env_str("DATA_FALLBACK_ROOT", "").strip()
    if configured:
        return Path(configured)
    if _running_from_project_repo():
        return Path.home() / ".subnotifyhub" / "dev-data"
    return Path("/tmp/emby_notifier_data")


# 本进程里「配置在 /data 下、写不了而改写到兜底目录」的存储：配置路径 -> 兜底路径。
# 只记真实兜底；从仓库跑时的强制本地兜底是有意的，不记。记下后保留到进程重启，因为数据已经写进兜底目录。
# 本模块只能用标准库（tests/contract/test_runtime_env_purity.py），打日志和对外告警在 core.data_paths。
_DATA_FALLBACK_RECORDS: dict[str, str] = {}


def record_data_fallback(configured: str | Path, fallback: str | Path) -> None:
    """Record that a managed path was redirected to the data fallback root."""
    _DATA_FALLBACK_RECORDS[str(configured)] = str(fallback)


def data_fallback_records() -> list[tuple[str, str]]:
    """Return recorded (configured, fallback) pairs, sorted by configured path."""
    return sorted(_DATA_FALLBACK_RECORDS.items())


def reset_data_fallback_records() -> None:
    """Forget recorded fallbacks (tests only)."""
    _DATA_FALLBACK_RECORDS.clear()


# =============================================================================
# Process Configuration
# =============================================================================
# Functions for process-level settings like worker counts and debug flags.


def debug_imports_enabled() -> bool:
    """Whether to emit optional import-time deprecation warnings.

    Controlled by EMBY_NOTIFIER_DEBUG_IMPORTS environment variable.
    Set to "1" to enable debug import warnings.

    Returns:
        True if debug imports are enabled, False otherwise
    """
    # Keep legacy semantics: only "1" enables.
    return env_str("EMBY_NOTIFIER_DEBUG_IMPORTS", "").strip() == "1"


def get_web_access_session_root() -> Path | None:
    """Dedicated browser-session directory shared by the web login tool and search workers.

    Controlled by WEB_ACCESS_SESSION_ROOT; unset means browser-backed sources have no profile.
    """
    value = env_str("WEB_ACCESS_SESSION_ROOT", "").strip()
    return Path(value) if value else None


def get_web_concurrency_raw() -> str:
    """Raw worker count from environment variables.

    Checks WEB_CONCURRENCY, UVICORN_WORKERS, and WORKERS in order.

    Returns:
        Raw string value of worker count, or empty string if not set
    """
    v = env_str("WEB_CONCURRENCY", "").strip()
    if v:
        return v
    v = env_str("UVICORN_WORKERS", "").strip()
    if v:
        return v
    return env_str("WORKERS", "").strip()


def allow_multi_worker() -> bool:
    """Whether multi-worker mode is allowed.

    Controlled by ALLOW_MULTI_WORKER environment variable.
    Accepts truthy values: '1', 'true', 'yes', 'on' (case-insensitive).

    Returns:
        True if multi-worker mode is allowed, False otherwise
    """
    return env_bool("ALLOW_MULTI_WORKER", False)


# =============================================================================
# Log Configuration
# =============================================================================
# Functions for logging-related settings.


def should_use_log_color() -> bool:
    """Whether console logging should use ANSI colors.

    Priority (highest to lowest):
    1. LOG_COLOR=0/false/no/off → disable colors
    2. NO_COLOR (any non-empty value) → disable colors (standard)
    3. LOG_FORCE_COLOR=1/true/yes/on → force enable colors (useful in Docker)
    4. Default: enable colors by default (Docker/log-panel friendly)

    To disable colors in Docker, set LOG_COLOR=0 or NO_COLOR=1.

    Returns:
        True if colors should be used, False otherwise
    """
    # 1) LOG_COLOR explicit disable (highest priority)
    v = env_str("LOG_COLOR", "").strip().lower()
    if v in ("0", "false", "no", "off"):
        return False

    # 2) NO_COLOR standard - any non-empty value disables colors
    # This should override explicit enable via LOG_COLOR=1.
    if env_str("NO_COLOR", "").strip():
        return False

    # (Optional) LOG_COLOR explicit enable.
    if v in ("1", "true", "yes", "on"):
        return True

    # 3) LOG_FORCE_COLOR - force enable (for Docker/non-TTY)
    fc = env_str("LOG_FORCE_COLOR", "").strip().lower()
    if fc in ("1", "true", "yes", "on"):
        return True

    # 4) Default: enable colors by default (Docker/log-panel friendly)
    # Still can be disabled by LOG_COLOR=0/false/no/off or NO_COLOR=1.
    return True


def get_log_file() -> str:
    """Path to the application log file.

    Returns:
        Path string to log file, empty means disabled by default.
    """
    return env_str("LOG_FILE", "").strip()


def get_access_log_flag_raw() -> str:
    """Raw access log flag from environment.

    Checks SHOW_ACCESS_LOG and ACCESS_LOG environment variables.

    Returns:
        Raw string value of access log flag, or empty string if not set
    """
    v = env_str("SHOW_ACCESS_LOG", "").strip()
    if v:
        return v
    return env_str("ACCESS_LOG", "").strip()
