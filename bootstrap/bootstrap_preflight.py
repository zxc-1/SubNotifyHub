from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Tuple

from core.data_paths import data_fallback_labels, is_project_local_data_path, project_repo_root, running_from_project_repo
from core.env_utils import env_str
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.preflight_helpers import dir_writable, path_writable
from core.runtime_env import (
    allow_multi_worker,
    get_admin_session_secret_path,
    get_data_fallback_root,
    get_env_path,
    get_poster_cache_dir,
    get_recent_store_path,
    get_ui_prefs_path,
    get_web_concurrency_raw,
)

biz = get_biz_logger(__name__)


def is_path_under(path: Path, prefix: str) -> bool:
    try:
        return str(path.resolve()).startswith(prefix)
    except (OSError, ValueError, RuntimeError) as e:
        biz.detail(f"路径解析失败（使用原始路径） - 路径={path}, prefix={prefix}, 原因={type(e).__name__}")
        return str(path).startswith(prefix)


def compute_runtime_paths() -> Tuple[Path, Path, Path]:
    """Compute persistence paths with a safe fallback when /data is not writable."""
    poster_cache_dir = get_poster_cache_dir()
    recent_store_path = get_recent_store_path()
    data_fallback_root = get_data_fallback_root()

    # Only fall back when the user did not explicitly set a custom path (i.e., still under /data).
    if is_path_under(poster_cache_dir, "/data") and not dir_writable(poster_cache_dir):
        fallback = data_fallback_root / "poster_cache"
        biz.warn("⚠️ /data 目录不可写：海报缓存将使用备用路径。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 备用路径=str(fallback))
        poster_cache_dir = fallback

    if is_path_under(recent_store_path, "/data") and not dir_writable(recent_store_path.parent):
        fallback = data_fallback_root / "recent_entries.json"
        biz.warn("⚠️ /data 目录不可写：最近入库记录将使用备用路径。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 备用路径=str(fallback))
        recent_store_path = fallback

    return poster_cache_dir, recent_store_path, data_fallback_root


def _parse_workers_from_args(arg_str: str) -> int | None:
    """Best-effort parse workers count from a command args string.

    Supports:
      - uvicorn: --workers N
      - gunicorn: --workers N, -w N
    """
    import shlex

    raw = str(arg_str or "").strip()
    if not raw:
        return None
    try:
        parts = shlex.split(raw)
    except (ValueError, TypeError) as e:
        biz.detail(f"命令参数解析失败（使用简单分割） - args={raw}, 原因={type(e).__name__}")
        parts = raw.split()

    def _grab(flag: str) -> int | None:
        try:
            if flag in parts:
                i = parts.index(flag)
                if i + 1 < len(parts):
                    return int(parts[i + 1])
        except (ValueError, TypeError, IndexError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：worker 数量提取失败（已忽略） - flag={flag}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            return None
        return None

    for f in ("--workers", "-w"):
        v = _grab(f)
        if v is not None:
            return v
    return None


def _detect_configured_workers() -> int:
    """Detect configured worker count (best-effort).

    Priority:
      1) explicit envs: WEB_CONCURRENCY / UVICORN_WORKERS / WORKERS
      2) command args envs: UVICORN_CMD_ARGS / GUNICORN_CMD_ARGS
      3) default 1
    """
    workers_env = get_web_concurrency_raw()
    try:
        if str(workers_env or "").strip():
            return max(1, int(str(workers_env).strip()))
    except (ValueError, TypeError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：worker 数量解析失败（已忽略） - value={workers_env}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    for k in ("UVICORN_CMD_ARGS", "GUNICORN_CMD_ARGS"):
        try:
            v = env_str(k, default="")
            n = _parse_workers_from_args(v)
            if n is not None:
                return max(1, int(n))
        except (ValueError, TypeError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：命令参数 worker 数量解析失败（已忽略） - env={k}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            continue
    return 1


def _allow_formal_repo_data_write() -> bool:
    return str(os.getenv("SUBNOTIFY_ALLOW_FORMAL_DATA_WRITE", "") or "").strip().lower() in {"1", "true", "yes", "on"}


def _reject_project_repo_data_paths(label_to_path: dict[str, Path]) -> None:
    if not running_from_project_repo() or _allow_formal_repo_data_write():
        return

    repo_data_root = project_repo_root() / "data"
    hits: list[tuple[str, str]] = []
    for label, path in label_to_path.items():
        if is_project_local_data_path(path):
            try:
                rel = path.resolve().relative_to(project_repo_root())
                hits.append((label, str(rel)))
            except (OSError, RuntimeError, ValueError):
                hits.append((label, str(path)))

    if not hits:
        return

    detail = ", ".join(f"{label}={value}" for label, value in hits)
    msg = (
        f"local runtime must not write repo/data without explicit opt-in: {detail}. "
        "Set SUBNOTIFY_ALLOW_FORMAL_DATA_WRITE=1 only when you intentionally need repo/data writes."
    )
    biz.fail(
        "❌ 检测到本地运行仍在写 repo/data：已拒绝启动。请改用临时目录，或显式设置 SUBNOTIFY_ALLOW_FORMAL_DATA_WRITE=1 放行。",
        stage="preflight_repo_data_guardrail",
        repo_data_root=str(repo_data_root),
        hits=detail,
    )
    raise ConfigurationError(msg)


def _init_preflight_state() -> tuple[Dict[str, Any], list[str]]:
    return {"storage_issues": [], "deps": {}}, []


def _check_optional_guessit(preflight: Dict[str, Any], warnings: list[str]) -> None:
    try:
        import guessit  # type: ignore  # noqa: F401

        preflight["deps"]["guessit"] = True
    except ImportError as e:
        biz.detail(f"依赖库缺失（匹配质量可能下降） - module=guessit, 原因={type(e).__name__}")
        preflight["deps"]["guessit"] = False
        warnings.append("dependency_missing: guessit (TMDB match may degrade)")


def _validate_pipeline_preflight() -> None:
    from notifier.service.dispatch import preflight_validate_dispatch
    from notifier.service.step_runner import preflight_validate_pipeline

    preflight_validate_pipeline()
    preflight_validate_dispatch()


def _enforce_config_schema(settings: Any, warnings: list[str]) -> None:
    try:
        sv = int(getattr(settings, "CONFIG_SCHEMA_VERSION", 1) or 1)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(f"配置版本解析失败（使用默认值 1） - 原因={type(e).__name__}")
        sv = 1
    if sv != 1:
        msg = f"CONFIG_SCHEMA_VERSION mismatch: got {sv}, expected 1"
        biz.fail(
            f"❌ 配置版本不匹配：当前版本 {sv}，期望版本 1。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            stage="preflight_config_schema",
            schema_version=sv,
            expected_version=1,
            config_strict=bool(getattr(settings, "CONFIG_STRICT", False)),
        )
        if getattr(settings, "CONFIG_STRICT", False):
            raise ConfigurationError(msg)
        warnings.append(msg)


def _enforce_layering_guard(settings: Any, warnings: list[str]) -> None:
    try:
        root = Path(__file__).resolve().parents[1]
        notifier_root = root / "notifier"
        bad: list[str] = []
        if notifier_root.exists():
            for p in notifier_root.rglob("*.py"):
                try:
                    txt = p.read_text(encoding="utf-8", errors="ignore")
                except (OSError, UnicodeDecodeError) as e:
                    biz.detail(f"文件读取失败（跳过） - 路径={p}, 原因={type(e).__name__}")
                    continue
                for ln in txt.splitlines():
                    s = ln.strip()
                    if s.startswith("#"):
                        continue
                    if s.startswith("from integrations") or s.startswith("import integrations"):
                        bad.append(str(p.relative_to(root)))
                        break
        if bad:
            msg = "layering_violation: notifier imports integrations: " + ", ".join(sorted(set(bad))[:20])
            biz.fail(
                "❌ 分层违规：notifier 模块直接导入了 integrations 模块。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                违规文件=", ".join(sorted(set(bad))[:5]),
            )
            if getattr(settings, "CONFIG_STRICT", False):
                raise ConfigurationError(msg)
            warnings.append(msg)
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：分层预检扫描失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            stage="preflight_layering_scan",
            exc_info=True,
        )


def _check_path_writable_collect(preflight: Dict[str, Any], warnings: list[str], label: str, path: Path, *, is_dir: bool = False) -> None:
    try:
        ok = path_writable(path, is_dir=is_dir)
        if not ok:
            preflight["storage_issues"].append({"label": label, "path": str(path), "writable": False})
            warnings.append(f"storage_not_writable: {label} -> {path}")
    except (OSError, ValueError, TypeError) as e:
        biz.detail(f"存储可写性检查失败 - label={label}, 路径={path}, 原因={type(e).__name__}")
        preflight["storage_issues"].append({"label": label, "path": str(path), "writable": False})
        warnings.append(f"storage_check_failed: {label} -> {path}")


def _collect_guardrail_paths(settings: Any, poster_cache_dir: Path, recent_store_path: Path) -> dict[str, Path]:
    return {
        "admin_password_file": Path(str(settings.ADMIN_PASSWORD_FILE)),
        "admin_session_secret": get_admin_session_secret_path(),
        "deadletter_dir": Path(str(getattr(settings, "NOTIFIER_DEADLETTER_DIR", "/data/deadletter"))),
        "tg_bot_db": Path(str(getattr(settings, "TG_BOT_DB_PATH", "/data/tg_bot.db"))),
        "tg_bot_poll_offset": Path(str(getattr(settings, "TG_BOT_POLL_OFFSET_PATH", "/data/tg_bot_offset.json"))),
        "ui_prefs": get_ui_prefs_path(),
        "env": get_env_path(),
        "recent_store": recent_store_path,
        "poster_cache_dir": poster_cache_dir,
    }


def _report_data_fallback(warnings: list[str], guardrail_paths: dict[str, Path]) -> None:
    labels = data_fallback_labels(guardrail_paths)
    if not labels:
        return
    warnings.extend(f"storage_data_fallback: {label} -> {guardrail_paths[label]}" for label in labels)
    biz.warn(
        "⚠️ 部分存储项落在兜底目录：配置在 /data 下的路径不可写，数据改写到兜底目录，重建容器后可能丢失。"
        "建议：检查 /data 卷是否只读挂载、属主是否为容器内运行用户（uid 1000）。",
        兜底的存储项=", ".join(labels),
        兜底目录=str(get_data_fallback_root()),
    )


def _check_storage_targets(preflight: Dict[str, Any], warnings: list[str], guardrail_paths: dict[str, Path]) -> None:
    _reject_project_repo_data_paths(guardrail_paths)
    for label, path in guardrail_paths.items():
        _check_path_writable_collect(preflight, warnings, label, path, is_dir=label in {"deadletter_dir", "poster_cache_dir"})
    _report_data_fallback(warnings, guardrail_paths)


def _enforce_role_all_guard(settings: Any) -> None:
    """Delivery invariant: this project ships ONLY as single-container APP_ROLE=all.

    The api/worker split roles remain in the codebase as historical capability but are
    not a delivery target. Rejecting non-all at startup makes "split deployment" a dead
    scenario: any process-split state divergence (e.g. per-process app.state.* singletons)
    cannot occur because such a process refuses to boot. There is intentionally NO bypass
    env — flipping to split requires a code change, which is the whole point.
    """
    role = str(getattr(settings, "APP_ROLE", "all") or "all").strip().lower()
    if role == "all":
        return
    msg = (
        f"unsupported APP_ROLE={role!r}: this project is delivered ONLY as single-container APP_ROLE=all. "
        "The api/worker split roles are historical capability, not a delivery target. "
        "Set APP_ROLE=all (see docker-compose.yaml). There is no bypass env by design."
    )
    biz.fail(
        f"❌ 不支持的 APP_ROLE={role!r}：本项目只以单容器 APP_ROLE=all 交付，不支持 api/worker 拆分部署。请设置 APP_ROLE=all。",
        stage="preflight_role_all",
        app_role=role,
    )
    raise ConfigurationError(msg)


def _enforce_multi_worker_guard(settings: Any, warnings: list[str]) -> None:
    workers = _detect_configured_workers()
    allow_multi = allow_multi_worker()
    role = str(getattr(settings, "APP_ROLE", "api") or "api").strip().lower()
    if workers > 1 and not allow_multi:
        msg = (
            f"multi-worker not supported (detected workers={workers}, APP_ROLE={role}). "
            "This app keeps local state (recent entries/poster cache/outbox) and background loops; "
            "use workers=1 or deploy split roles (APP_ROLE=api + APP_ROLE=worker). "
            "Set ALLOW_MULTI_WORKER=1 to bypass (NOT recommended)."
        )
        biz.fail(
            f"❌ 不支持多 worker 模式：检测到 workers={workers}，APP_ROLE={role}。请使用 workers=1 或拆分角色部署。",
            stage="preflight_multi_worker",
            workers=workers,
            app_role=role,
            allow_multi_worker=bool(allow_multi),
        )
        raise ConfigurationError(msg)
    if workers > 1:
        warnings.append(f"multi_worker_detected: {workers} (local state may be inconsistent)")


def _write_preflight_state(app: Any, preflight: Dict[str, Any], warnings: list[str]) -> None:
    try:
        app.state.preflight = preflight
        app.state.health_warnings = warnings
    except (ValueError, TypeError, AttributeError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：预检状态设置失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def run_preflight_checks(
    *,
    app: Any,
    settings: Any,
    poster_cache_dir: Path,
    recent_store_path: Path,
) -> Tuple[Dict[str, Any], list[str]]:
    """Populate app.state.preflight + app.state.health_warnings."""

    preflight, warnings = _init_preflight_state()
    _enforce_role_all_guard(settings)
    _check_optional_guessit(preflight, warnings)
    _validate_pipeline_preflight()
    _enforce_config_schema(settings, warnings)
    _enforce_layering_guard(settings, warnings)
    guardrail_paths = _collect_guardrail_paths(settings, poster_cache_dir, recent_store_path)
    _check_storage_targets(preflight, warnings, guardrail_paths)
    _enforce_multi_worker_guard(settings, warnings)
    _write_preflight_state(app, preflight, warnings)
    return preflight, warnings
