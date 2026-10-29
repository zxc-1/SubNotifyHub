from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_bool, env_float, env_int, env_str
from core.logging import get_biz_logger
from services.crawler.external_metadata_config import (
    ExternalMetadataConfig,
    external_metadata_config_from_storage,
    external_metadata_config_to_storage,
)
from services.crawler.external_search_config import DEFAULT_SEARCH_PROVIDERS, normalize_search_providers

biz = get_biz_logger(__name__)


@dataclass(frozen=True, slots=True)
class CrawlerOverridesStore:
    read: Callable[[], dict[str, Any]]
    write: Callable[[dict[str, Any]], None]
    deep_merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
    sanitize_ui_config_tree: Callable[[dict[str, Any]], dict[str, Any]]
    default_config_from_env: Callable[[], dict[str, Any]]
    build_ui_config: Callable[[], dict[str, Any]]


def _overrides_path() -> Path:
    # Allow override via env; default to /app/data (docker volume friendly)
    configured = env_str("CRAWLER_OVERRIDES_FILE", "/data/crawler_overrides.json")
    resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name="crawler_overrides.json")
    if used_fallback:
        biz.warn_once(
            "⚠️ crawler 覆盖配置路径不可写：已自动回退到可写目录。",
            key=f"crawler_admin_overrides_path_fallback:{configured}",
            count_repeats=False,
            原路径=str(configured),
            备用路径=str(resolved),
            建议="如需固定路径，请设置 CRAWLER_OVERRIDES_FILE 到可写目录。",
        )
    return resolved


def _read_overrides() -> dict[str, Any]:
    path = _overrides_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8") or "{}") or {}
            if isinstance(data, dict):
                return data
            biz.warn(
                "⚠️ crawler 覆盖配置读取失败：根节点必须是 JSON 对象，已回退为空配置。建议：请检查 overrides 文件内容。",
                文件=str(path),
                实际类型=type(data).__name__,
            )
            return {}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError) as e:
        biz.warn(
            "⚠️ crawler 覆盖配置读取失败：已回退为空配置。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件=str(path),
            建议="检查 JSON 格式是否正确、文件权限是否可读。",
            exc=e,
        )
        return {}
    return {}


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base or {})
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _normalize_browser_type(value: Any) -> str:
    raw = str(value or "").strip().lower()
    return raw if raw in {"chromium", "firefox"} else "chromium"


def _coerce_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return bool(value)


def _sanitize_ui_config_tree(cfg: dict[str, Any]) -> dict[str, Any]:
    data = dict(cfg or {})
    browser_cfg = data.get("browser")
    if isinstance(browser_cfg, dict):
        sanitized_browser = dict(browser_cfg)
        sanitized_browser.pop("backend", None)
        sanitized_browser["type"] = _normalize_browser_type(sanitized_browser.get("type"))
        data["browser"] = sanitized_browser
    data["external_metadata"] = external_metadata_config_to_storage(external_metadata_config_from_storage(data))
    data.pop("searchProviders", None)
    external_search = data.get("external_search")
    if isinstance(external_search, dict):
        providers, _had_invalid = normalize_search_providers(external_search.get("providers", []))
        data["external_search"] = {"providers": providers}
    return data


def _default_config_from_env() -> dict[str, Any]:
    """Default UI config.

    IMPORTANT: do NOT read env vars directly here.
    Use crawler.config as the source of truth to avoid UI/runtime drift.
    """
    try:
        from crawler.config import load_crawler_config

        c = load_crawler_config()
        crawler_enabled = _coerce_bool(getattr(c, "enabled", False))
        http_conc = int(getattr(c, "http_concurrency", 10) or 10)
        poll_ms = int(getattr(c, "poll_interval_ms", 500) or 500)
        planner_enabled = _coerce_bool(getattr(c, "planner_enabled", False))
        planner_cron = str(getattr(c, "planner_cron", "") or "")
        planner_run_on_start = _coerce_bool(getattr(c, "planner_run_on_start", False))
        ua = str(getattr(c, "network_user_agent", "") or "")
        proxy_url = str(getattr(c, "network_proxy_url", "") or "")
        timeout_s = int(getattr(c, "network_timeout_s", 25) or 25)
        browser_type = _normalize_browser_type(getattr(c, "browser_type", "chromium"))

        web_access_enabled = _coerce_bool(getattr(c, "web_access_enabled", True), default=True)
        web_access_timeout_s = float(getattr(c, "web_access_timeout_s", 25.0) or 25.0)
        web_access_max_attempts = int(getattr(c, "web_access_max_attempts", 2) or 2)
        web_access_session_ttl_s = float(getattr(c, "web_access_session_ttl_s", 12 * 3600.0) or 12 * 3600.0)
        web_access_preheat_enabled = _coerce_bool(getattr(c, "web_access_preheat_enabled", False))
        web_access_preheat_interval_s = float(getattr(c, "web_access_preheat_interval_s", 900.0) or 900.0)
        circuit_fail_threshold = int(getattr(c, "circuit_fail_threshold", 4) or 4)
        circuit_cool_down_s = float(getattr(c, "circuit_cool_down_s", 60.0) or 60.0)
        circuit_cool_down_jitter_s = float(getattr(c, "circuit_cool_down_jitter_s", 30.0) or 30.0)

        d115_enabled = _coerce_bool(getattr(c, "deliver_115_enabled", False))
        d115_retry = int(getattr(c, "deliver_115_retry", 3) or 3)
        d115_timeout = int(getattr(c, "deliver_115_timeout_s", 30) or 30)
        d115_path = str(getattr(c, "deliver_115_save_path", "") or "")

        cd2_enabled = _coerce_bool(getattr(c, "deliver_cd2_enabled", False))
        cd2_url = str(getattr(c, "deliver_cd2_url", "") or "")
        cd2_api_key = str(getattr(c, "deliver_cd2_api_key", "") or "")
        cd2_path = str(getattr(c, "deliver_cd2_save_path", "") or "")
        deliver_notify_enabled = _coerce_bool(getattr(c, "deliver_notify_enabled", True), default=True)
        deliver_notify_success = _coerce_bool(getattr(c, "deliver_notify_success", deliver_notify_enabled), default=deliver_notify_enabled)
        deliver_notify_failed = _coerce_bool(getattr(c, "deliver_notify_failed", deliver_notify_enabled), default=deliver_notify_enabled)
    except Exception as e:
        biz.warn(
            "⚠️ 读取 crawler 配置失败：已回退到环境变量（通过 env_utils 解析）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            建议="若 UI 显示状态异常，请检查 crawler/config.py 是否可导入，以及 overrides JSON 是否可读。",
            exc=e,
        )
        crawler_enabled = env_bool("CRAWLER_ENABLED", True)
        http_conc = env_int("CRAWLER_HTTP_CONCURRENCY", 10, min_value=1)
        poll_ms = env_int("CRAWLER_JOB_POLL_INTERVAL_MS", 500, min_value=100)
        planner_enabled = env_bool("CRAWLER_PLANNER_ENABLED", False)
        planner_cron = env_str("CRAWLER_PLANNER_CRON", "") or ""
        planner_run_on_start = env_bool("CRAWLER_PLANNER_RUN_ON_START", False)
        ua = env_str(
            "CRAWLER_USER_AGENT",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        )
        proxy_url = env_str("CRAWLER_PROXY_URL", "")
        timeout_s = env_int("CRAWLER_HTTP_TIMEOUT_S", 25, min_value=3)
        browser_type = _normalize_browser_type(env_str("CRAWLER_BROWSER_TYPE", "chromium"))

        web_access_enabled = env_bool("CRAWLER_WEB_ACCESS_ENABLED", True)
        web_access_timeout_s = max(3.0, env_float("CRAWLER_WEB_ACCESS_TIMEOUT_S", float(env_int("CRAWLER_HTTP_TIMEOUT_S", 25)), min_value=1.0))
        web_access_max_attempts = max(1, env_int("CRAWLER_WEB_ACCESS_MAX_ATTEMPTS", 2))
        web_access_session_ttl_s = max(1.0, env_float("CRAWLER_WEB_ACCESS_SESSION_TTL_S", 12 * 3600.0, min_value=1.0))
        web_access_preheat_enabled = env_bool("CRAWLER_WEB_ACCESS_PREHEAT_ENABLED", False)
        web_access_preheat_interval_s = max(30.0, env_float("CRAWLER_WEB_ACCESS_PREHEAT_INTERVAL_S", 900.0, min_value=1.0))
        circuit_fail_threshold = env_int("CRAWLER_CIRCUIT_FAIL_THRESHOLD", 4, min_value=1)
        circuit_cool_down_s = env_float("CRAWLER_CIRCUIT_COOL_DOWN_S", 60.0, min_value=1.0)
        circuit_cool_down_jitter_s = env_float("CRAWLER_CIRCUIT_COOL_DOWN_JITTER_S", 30.0, min_value=0.0)
        d115_enabled = env_bool("CRAWLER_DELIVER_115_ENABLED", False)
        d115_retry = env_int("CRAWLER_DELIVER_115_RETRY", 3, min_value=0)
        d115_timeout = env_int("CRAWLER_DELIVER_115_TIMEOUT_S", 30, min_value=5)
        d115_path = env_str("CRAWLER_SAVE_PATH_115", "") or ""
        cd2_enabled = env_bool("CRAWLER_DELIVER_CD2_ENABLED", False)
        cd2_url = env_str("CD2_URL", "")
        cd2_api_key = env_str("CD2_API_KEY", "")
        cd2_path = env_str("CRAWLER_SAVE_PATH_CD2", "") or ""
        deliver_notify_enabled = env_bool("CRAWLER_DELIVER_NOTIFY_ENABLED", True)
        deliver_notify_success = bool(deliver_notify_enabled)
        deliver_notify_failed = bool(deliver_notify_enabled)

    return {
        "crawler": {
            "enabled": crawler_enabled,
            "http_concurrency": max(1, int(http_conc or 10)),
            "poll_interval_ms": max(100, int(poll_ms or 30000)),
            "web_access": {
                "enabled": bool(web_access_enabled),
                "timeout_s": max(3.0, float(web_access_timeout_s or 25.0)),
                "max_attempts": max(1, int(web_access_max_attempts or 2)),
                "session_ttl_s": max(1.0, float(web_access_session_ttl_s or 12 * 3600.0)),
                "preheat_enabled": bool(web_access_preheat_enabled),
                "preheat_interval_s": max(30.0, float(web_access_preheat_interval_s or 900.0)),
                "circuit_fail_threshold": max(1, int(circuit_fail_threshold or 4)),
                "circuit_cool_down_s": max(1.0, float(circuit_cool_down_s or 60.0)),
                "circuit_cool_down_jitter_s": max(0.0, float(circuit_cool_down_jitter_s or 30.0)),
            },
        },
        "planner": {
            "enabled": bool(planner_enabled),
            "cron": planner_cron or "",
            "run_on_start": bool(planner_run_on_start),
        },
        "network": {
            "user_agent": ua,
            "proxy_url": proxy_url,
            "timeout_s": max(3, int(timeout_s or 15)),
        },
        "browser": {
            "type": browser_type,
        },
        "deliver_115": {
            "enabled": bool(d115_enabled),
            "retry": max(0, int(d115_retry or 3)),
            "timeout_s": max(5, int(d115_timeout or 30)),
            "save_path": d115_path,
        },
        "deliver": {
            # Global delivery result notification switch (115 + CD2)
            "notify_enabled": bool(deliver_notify_enabled),
            "notify_success": bool(deliver_notify_success),
            "notify_failed": bool(deliver_notify_failed),
        },
        "deliver_cd2": {
            "enabled": bool(cd2_enabled),
            "url": cd2_url,
            "api_key": cd2_api_key,
            "save_path": cd2_path,
        },
        "x1080x": {},
        "deliver_defaults": {
            # 供 UI 预填与快速投递使用
            "default_save_path": "",
            "save_path_115": d115_path,
            "save_path_cd2": cd2_path,
        },
        "external_metadata": external_metadata_config_to_storage(ExternalMetadataConfig()),
        "external_search": {
            "providers": [dict(item) for item in DEFAULT_SEARCH_PROVIDERS],
        },
        "storage": {
            "items_keep_days": env_int("CRAWLER_ITEMS_KEEP_DAYS", 30, min_value=0),
            "tasks_keep_days": env_int("CRAWLER_TASKS_KEEP_DAYS", 30, min_value=0),
        },
        "advanced": {
            "scan_concurrency": env_int("CRAWLER_SCAN_CONCURRENCY", 2, min_value=1),
            "delivery_concurrency": env_int("CRAWLER_DELIVERY_CONCURRENCY", 2, min_value=1),
            "failed_keep_days": env_int("CRAWLER_FAILED_KEEP_DAYS", 7, min_value=0),
            "success_keep_days": env_int("CRAWLER_SUCCESS_KEEP_DAYS", 3, min_value=0),
            "log_level": env_str("CRAWLER_LOG_LEVEL", "INFO") or "INFO",
        },
    }


def _load_ui_config() -> dict[str, Any]:
    base = _default_config_from_env()
    overrides = _read_overrides()
    return _sanitize_ui_config_tree(_deep_merge(base, overrides))


def _write_overrides(new_overrides: dict[str, Any]) -> None:
    path = _overrides_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(new_overrides, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def overrides_store() -> CrawlerOverridesStore:
    return CrawlerOverridesStore(
        read=_read_overrides,
        write=_write_overrides,
        deep_merge=_deep_merge,
        sanitize_ui_config_tree=_sanitize_ui_config_tree,
        default_config_from_env=_default_config_from_env,
        build_ui_config=_load_ui_config,
    )


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    return _deep_merge(base, patch)


def sanitize_ui_config_tree(cfg: dict[str, Any]) -> dict[str, Any]:
    return _sanitize_ui_config_tree(cfg)


def default_config_from_env() -> dict[str, Any]:
    return _default_config_from_env()


def build_ui_config() -> dict[str, Any]:
    return _load_ui_config()
