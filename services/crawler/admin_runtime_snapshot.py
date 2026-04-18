from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Callable

from fastapi import Request

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_bool, env_float, env_int, env_str
from core.logging import get_biz_logger
from core.suppress import suppress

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
            原路径=str(configured),
            备用路径=str(resolved),
            建议="如需固定路径，请设置 CRAWLER_OVERRIDES_FILE 到可写目录。",
        )
    return resolved


def _read_overrides() -> dict[str, Any]:
    path = _overrides_path()
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8") or "{}") or {}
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


def _sanitize_ui_config_tree(cfg: dict[str, Any]) -> dict[str, Any]:
    data = dict(cfg or {})
    browser_cfg = data.get("browser")
    if isinstance(browser_cfg, dict):
        sanitized_browser = dict(browser_cfg)
        sanitized_browser.pop("backend", None)
        sanitized_browser["type"] = _normalize_browser_type(sanitized_browser.get("type"))
        data["browser"] = sanitized_browser
    return data


def _default_config_from_env() -> dict[str, Any]:
    """Default UI config.

    IMPORTANT: do NOT read env vars directly here.
    Use crawler.config as the source of truth to avoid UI/runtime drift.
    """
    try:
        from crawler.config import load_crawler_config

        c = load_crawler_config()
        crawler_enabled = bool(getattr(c, "enabled", False))
        http_conc = int(getattr(c, "http_concurrency", 10) or 10)
        poll_ms = int(getattr(c, "poll_interval_ms", 30000) or 30000)
        planner_enabled = bool(getattr(c, "planner_enabled", True))
        planner_cron = str(getattr(c, "planner_cron", "0 3 * * *") or "0 3 * * *")
        planner_run_on_start = bool(getattr(c, "planner_run_on_start", False))
        ua = str(getattr(c, "network_user_agent", "") or "")
        proxy_url = str(getattr(c, "network_proxy_url", "") or "")
        timeout_s = int(getattr(c, "network_timeout_s", 15) or 15)
        browser_type = _normalize_browser_type(getattr(c, "browser_type", "chromium"))

        web_access_enabled = bool(getattr(c, "web_access_enabled", True))
        web_access_timeout_s = float(getattr(c, "web_access_timeout_s", 25.0) or 25.0)
        web_access_max_attempts = int(getattr(c, "web_access_max_attempts", 2) or 2)
        web_access_session_ttl_s = float(getattr(c, "web_access_session_ttl_s", 12 * 3600.0) or 12 * 3600.0)
        web_access_preheat_enabled = bool(getattr(c, "web_access_preheat_enabled", False))
        web_access_preheat_interval_s = float(getattr(c, "web_access_preheat_interval_s", 900.0) or 900.0)
        circuit_fail_threshold = int(getattr(c, "circuit_fail_threshold", 4) or 4)
        circuit_cool_down_s = float(getattr(c, "circuit_cool_down_s", 60.0) or 60.0)
        circuit_cool_down_jitter_s = float(getattr(c, "circuit_cool_down_jitter_s", 30.0) or 30.0)

        d115_enabled = bool(getattr(c, "deliver_115_enabled", True))
        d115_retry = int(getattr(c, "deliver_115_retry", 3) or 3)
        d115_timeout = int(getattr(c, "deliver_115_timeout_s", 30) or 30)
        d115_path = str(getattr(c, "deliver_115_save_path", "") or "")

        cd2_enabled = bool(getattr(c, "deliver_cd2_enabled", False))
        cd2_url = str(getattr(c, "deliver_cd2_url", "") or "")
        cd2_api_key = str(getattr(c, "deliver_cd2_api_key", "") or "")
        cd2_path = str(getattr(c, "deliver_cd2_save_path", "") or "")
        deliver_notify_enabled = bool(getattr(c, "deliver_notify_enabled", getattr(c, "deliver_cd2_notify_enabled", True)))
    except Exception as e:
        biz.warn(
            "⚠️ 读取 crawler 配置失败：已回退到环境变量（通过 env_utils 解析）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            建议="若 UI 显示状态异常，请检查 crawler/config.py 是否可导入，以及 overrides JSON 是否可读。",
            exc=e,
        )
        crawler_enabled = env_bool("CRAWLER_ENABLED", True)
        http_conc = env_int("CRAWLER_HTTP_CONCURRENCY", 10, min_value=1)
        poll_ms = env_int("CRAWLER_POLL_INTERVAL_MS", 30000, min_value=100)
        planner_enabled = env_bool("CRAWLER_PLANNER_ENABLED", True)
        planner_cron = env_str("CRAWLER_PLANNER_CRON", "0 3 * * *") or "0 3 * * *"
        planner_run_on_start = env_bool("CRAWLER_PLANNER_RUN_ON_START", False)
        ua = env_str(
            "CRAWLER_USER_AGENT",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        )
        proxy_url = env_str("CRAWLER_PROXY_URL", "")
        timeout_s = env_int("CRAWLER_HTTP_TIMEOUT_S", 15, min_value=3)
        browser_type = _normalize_browser_type(env_str("CRAWLER_BROWSER_TYPE", "chromium"))

        web_access_enabled = env_bool("CRAWLER_WEB_ACCESS_ENABLED", True)
        web_access_timeout_s = max(3.0, env_float("CRAWLER_WEB_ACCESS_TIMEOUT_S", float(env_int("CRAWLER_HTTP_TIMEOUT_S", 25)), min_value=1.0))
        web_access_max_attempts = max(1, env_int("CRAWLER_WEB_ACCESS_MAX_ATTEMPTS", 2))
        web_access_session_ttl_s = max(60.0, env_float("CRAWLER_WEB_ACCESS_SESSION_TTL_S", 12 * 3600.0, min_value=1.0))
        web_access_preheat_enabled = env_bool("CRAWLER_WEB_ACCESS_PREHEAT_ENABLED", False)
        web_access_preheat_interval_s = max(30.0, env_float("CRAWLER_WEB_ACCESS_PREHEAT_INTERVAL_S", 900.0, min_value=1.0))
        circuit_fail_threshold = env_int("CRAWLER_CIRCUIT_FAIL_THRESHOLD", 4, min_value=1)
        circuit_cool_down_s = env_float("CRAWLER_CIRCUIT_COOL_DOWN_S", 60.0, min_value=1.0)
        circuit_cool_down_jitter_s = env_float("CRAWLER_CIRCUIT_COOL_DOWN_JITTER_S", 30.0, min_value=0.0)
        d115_enabled = env_bool("CRAWLER_DELIVER_115_ENABLED", True)
        d115_retry = env_int("CRAWLER_DELIVER_115_RETRY", 3, min_value=0)
        d115_timeout = env_int("CRAWLER_DELIVER_115_TIMEOUT_S", 30, min_value=5)
        d115_path = env_str("CRAWLER_SAVE_PATH_115", "") or ""
        cd2_enabled = env_bool("CRAWLER_DELIVER_CD2_ENABLED", False)
        cd2_url = env_str("CD2_URL", "")
        cd2_api_key = env_str("CD2_API_KEY", "")
        cd2_path = env_str("CRAWLER_SAVE_PATH_CD2", "") or ""
        deliver_notify_enabled = env_bool("CRAWLER_DELIVER_NOTIFY_ENABLED", env_bool("CRAWLER_DELIVER_CD2_NOTIFY_ENABLED", True))

    return {
        "crawler": {
            "enabled": crawler_enabled,
            "http_concurrency": max(1, int(http_conc or 10)),
            "poll_interval_ms": max(100, int(poll_ms or 30000)),
            "web_access": {
                "enabled": bool(web_access_enabled),
                "timeout_s": max(3.0, float(web_access_timeout_s or 25.0)),
                "max_attempts": max(1, int(web_access_max_attempts or 2)),
                "session_ttl_s": max(60.0, float(web_access_session_ttl_s or 12 * 3600.0)),
                "preheat_enabled": bool(web_access_preheat_enabled),
                "preheat_interval_s": max(30.0, float(web_access_preheat_interval_s or 900.0)),
                "circuit_fail_threshold": max(1, int(circuit_fail_threshold or 4)),
                "circuit_cool_down_s": max(1.0, float(circuit_cool_down_s or 60.0)),
                "circuit_cool_down_jitter_s": max(0.0, float(circuit_cool_down_jitter_s or 30.0)),
            },
        },
        "planner": {
            "enabled": bool(planner_enabled),
            "cron": planner_cron or "0 3 * * *",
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
        },
        "deliver_cd2": {
            "enabled": bool(cd2_enabled),
            "url": cd2_url,
            "api_key": cd2_api_key,
            "save_path": cd2_path,
            # Backward-compat: keep this field for older UIs; new UI reads deliver.notify_enabled
            "notify_enabled": bool(deliver_notify_enabled),
        },
        "x1080x": {},
        "deliver_defaults": {
            # 供 UI 预填与快速投递使用
            "default_save_path": "",
            "save_path_115": d115_path,
            "save_path_cd2": cd2_path,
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


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or 0)
    except Exception:
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return default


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


def as_int(value: Any, default: int = 0) -> int:
    return _as_int(value, default)


def as_float(value: Any, default: float = 0.0) -> float:
    return _as_float(value, default)


def _mask_db_path(path: str) -> str:
    masked = str(path or "")
    try:
        if masked:
            p = Path(masked)
            masked = str(p.parent / p.name)
    except (OSError, TypeError, ValueError):
        return masked
    return masked


def _empty_web_access_report() -> dict[str, Any]:
    return {
        "metrics": {"rows": [], "totals": {}},
        "health": [],
        "sessions": [],
        "page_sessions": [],
        "asset_sessions": [],
        "domain_governance": [],
    }


def load_web_access_report(request: Request) -> dict[str, Any]:
    report = _empty_web_access_report()
    try:
        web_access_service = getattr(request.app.state, "crawler_web_access_service", None)
        if web_access_service is not None and hasattr(web_access_service, "report"):
            snapshot = web_access_service.report()
            if isinstance(snapshot, dict):
                report = {
                    "metrics": snapshot.get("metrics") if isinstance(snapshot.get("metrics"), dict) else {"rows": [], "totals": {}},
                    "health": snapshot.get("health") if isinstance(snapshot.get("health"), list) else [],
                    "sessions": snapshot.get("sessions") if isinstance(snapshot.get("sessions"), list) else [],
                    "page_sessions": snapshot.get("sessions") if isinstance(snapshot.get("sessions"), list) else [],
                    "asset_sessions": [],
                    "domain_governance": snapshot.get("domain_governance") if isinstance(snapshot.get("domain_governance"), list) else [],
                }
        asset_service = getattr(request.app.state, "crawler_asset_service", None)
        if asset_service is not None and hasattr(asset_service, "report"):
            asset_snapshot = asset_service.report()
            if isinstance(asset_snapshot, dict):
                report["asset_sessions"] = asset_snapshot.get("sessions") if isinstance(asset_snapshot.get("sessions"), list) else []
    except Exception as exc:
        suppress(site="services/crawler/admin_runtime_snapshot:load_web_access_report", exc=exc, logger=biz, fallback=None)
        return _empty_web_access_report()
    return report


def load_crawler_config_snapshot(
    *,
    load_ui_config: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    load_ui_config_func = load_ui_config or _load_ui_config
    cfg0 = load_ui_config_func()
    cfg = cfg0 if isinstance(cfg0, dict) else {}
    crawler_cfg = cfg.get("crawler", {}) if isinstance(cfg, dict) else {}
    web_access_cfg = crawler_cfg.get("web_access", {}) if isinstance(crawler_cfg, dict) else {}
    web_access_cfg = web_access_cfg if isinstance(web_access_cfg, dict) else {}
    deliver115_cfg = cfg.get("deliver_115", {}) if isinstance(cfg, dict) else {}
    delivercd2_cfg = cfg.get("deliver_cd2", {}) if isinstance(cfg, dict) else {}
    deliver_global = cfg.get("deliver", {}) if isinstance(cfg, dict) else {}
    planner_cfg = cfg.get("planner", {}) if isinstance(cfg, dict) else {}
    browser_cfg = cfg.get("browser", {}) if isinstance(cfg, dict) else {}

    snapshot: dict[str, Any] = {
        "crawler_enabled": bool(crawler_cfg.get("enabled", True)) if isinstance(crawler_cfg, dict) else True,
        "web_access_enabled": bool(web_access_cfg.get("enabled", True)),
        "browser_type": _normalize_browser_type(browser_cfg.get("type")),
        "web_access_timeout_s": _as_float(web_access_cfg.get("timeout_s") or 25.0, 25.0),
        "web_access_max_attempts": _as_int(web_access_cfg.get("max_attempts") or 2, 2),
        "web_access_session_ttl_s": _as_float(web_access_cfg.get("session_ttl_s") or 12 * 3600.0, 12 * 3600.0),
        "web_access_preheat_enabled": bool(web_access_cfg.get("preheat_enabled", False)),
        "web_access_preheat_interval_s": _as_float(web_access_cfg.get("preheat_interval_s") or 900.0, 900.0),
        "enabled115": bool(deliver115_cfg.get("enabled")) if isinstance(deliver115_cfg, dict) else False,
        "enabled_cd2": bool(delivercd2_cfg.get("enabled")) if isinstance(delivercd2_cfg, dict) else False,
        "notify_enabled": bool(deliver_global.get("notify_enabled", True)) if isinstance(deliver_global, dict) else True,
        "circuit_fail_threshold": max(1, _as_int(web_access_cfg.get("circuit_fail_threshold") or 4, 4)),
        "circuit_cool_down_s": max(1.0, _as_float(web_access_cfg.get("circuit_cool_down_s") or 60.0, 60.0)),
        "circuit_cool_down_jitter_s": max(0.0, _as_float(web_access_cfg.get("circuit_cool_down_jitter_s") or 30.0, 30.0)),
        "cron_enabled": bool(planner_cfg.get("enabled")) if isinstance(planner_cfg, dict) else False,
        "cron_expr": str(planner_cfg.get("cron") or "").strip() if isinstance(planner_cfg, dict) else "",
        "db_path": "",
        "db_ok": False,
        "ccfg": None,
    }

    try:
        from crawler.config import load_crawler_config

        ccfg = load_crawler_config()
        snapshot["ccfg"] = ccfg
        snapshot["db_path"] = str(getattr(ccfg, "db_path", "") or "")
        snapshot["db_ok"] = bool(str(snapshot["db_path"]).strip())
        snapshot["web_access_enabled"] = bool(getattr(ccfg, "web_access_enabled", snapshot["web_access_enabled"]))
        snapshot["web_access_timeout_s"] = _as_float(
            getattr(ccfg, "web_access_timeout_s", snapshot["web_access_timeout_s"]) or snapshot["web_access_timeout_s"],
            snapshot["web_access_timeout_s"],
        )
        snapshot["web_access_max_attempts"] = _as_int(
            getattr(ccfg, "web_access_max_attempts", snapshot["web_access_max_attempts"]) or snapshot["web_access_max_attempts"],
            snapshot["web_access_max_attempts"],
        )
        snapshot["web_access_session_ttl_s"] = _as_float(
            getattr(ccfg, "web_access_session_ttl_s", snapshot["web_access_session_ttl_s"]) or snapshot["web_access_session_ttl_s"],
            snapshot["web_access_session_ttl_s"],
        )
        snapshot["web_access_preheat_enabled"] = bool(getattr(ccfg, "web_access_preheat_enabled", snapshot["web_access_preheat_enabled"]))
        snapshot["web_access_preheat_interval_s"] = _as_float(
            getattr(ccfg, "web_access_preheat_interval_s", snapshot["web_access_preheat_interval_s"]) or snapshot["web_access_preheat_interval_s"],
            snapshot["web_access_preheat_interval_s"],
        )
        snapshot["browser_type"] = _normalize_browser_type(getattr(ccfg, "browser_type", snapshot["browser_type"]))
        snapshot["circuit_fail_threshold"] = max(
            1,
            _as_int(
                getattr(ccfg, "circuit_fail_threshold", snapshot["circuit_fail_threshold"]) or snapshot["circuit_fail_threshold"],
                snapshot["circuit_fail_threshold"],
            ),
        )
        snapshot["circuit_cool_down_s"] = max(
            1.0,
            _as_float(
                getattr(ccfg, "circuit_cool_down_s", snapshot["circuit_cool_down_s"]) or snapshot["circuit_cool_down_s"],
                snapshot["circuit_cool_down_s"],
            ),
        )
        snapshot["circuit_cool_down_jitter_s"] = max(
            0.0,
            _as_float(
                getattr(ccfg, "circuit_cool_down_jitter_s", snapshot["circuit_cool_down_jitter_s"]) or snapshot["circuit_cool_down_jitter_s"],
                snapshot["circuit_cool_down_jitter_s"],
            ),
        )
    except Exception as exc:
        suppress(site="services/crawler/admin_runtime_snapshot:load_crawler_config_snapshot", exc=exc, logger=biz, fallback=None)
        snapshot["db_ok"] = False
    return snapshot


def query_db_health(config_snapshot: dict[str, Any]) -> dict[str, Any]:
    path = str(config_snapshot.get("db_path") or "")
    masked = _mask_db_path(path)
    return {"ok": bool(config_snapshot.get("db_ok")), "path_masked": masked, "path": masked}
