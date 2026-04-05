from __future__ import annotations

import json
from inspect import isawaitable
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_bool, env_float, env_int, env_str
from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress
from core.time_utils import utc_now
from services.crawler.item_query_handlers import (
    ItemsQueryError,
)
from services.crawler.item_query_handlers import (
    build_items_response as _build_items_response,
)
from services.crawler.item_query_handlers import (
    map_item_row as _map_item_row,
)
from services.crawler.item_query_handlers import (
    parse_items_query as _parse_items_query,
)
from services.crawler.item_query_handlers import (
    query_items_page as _query_items_page,
)
from services.crawler.runtime_bootstrap import CrawlerRuntimeBootstrap
from services.crawler.status_query_handlers import (
    build_status_response as _build_status_response,
)
from services.crawler.status_query_handlers import (
    query_queue_status as _query_queue_status,
)
from services.crawler.status_query_handlers import (
    query_subscription_status as _query_subscription_status,
)

biz = get_biz_logger(__name__)


def _resp_ok(data: Any = None, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}, "error": None}


def _resp_err(code: str, message: str = "", *, meta: dict[str, Any] | None = None, details: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "meta": meta or {},
        "error": {"code": code, "message": message or code, "details": details},
    }


_HOME_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HOME_CACHE_TTL_S = 60


def _now_ts() -> float:
    return utc_now().timestamp()


def _jsonable_cursor(v: Any) -> Any:
    """SQLitePool may return jsonb as dict or str depending on driver."""
    if v is None:
        return {}
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v) or {}
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            biz.warn(
                "⚠️ crawler 游标字段解析失败：无法将字符串解析为 JSON（已返回空对象）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原始值=str(v)[:200],
                建议="检查数据库 jsonb 字段是否被写入了非 JSON 内容。",
                exc=e,
            )
            return {}
    return {}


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


async def _get_pool(request: Request):
    pool = getattr(request.app.state, "crawler_db_pool", None)
    if pool is None:
        # Lazy-init DB pool for admin API (so crawler can be 'disabled' by default).
        try:
            from crawler.config import load_crawler_config
            from crawler.db.sqlite import SQLiteUnavailable, create_sqlite_pool, run_ddl

            cfg = load_crawler_config()
            db_path = str(getattr(cfg, "db_path", "") or "").strip()
            if db_path:
                try:
                    pool = await create_sqlite_pool(db_path, min_size=1, max_size=4)
                    # 只做一次幂等的 schema 初始化：用于订阅/投递/任务等功能。
                    try:
                        from pathlib import Path

                        from crawler.db.sqlite import run_ddl

                        ddl_path = Path(__file__).resolve().parents[2] / "crawler" / "db" / "ddl_sqlite.sql"
                        await run_ddl(pool, ddl_path)
                    except Exception as e:
                        # DDL 失败不应阻断读取 article（管理页）等只读功能；但会影响订阅/投递/任务。
                        biz.warn(
                            (
                                "⚠️ crawler DDL 初始化失败（已忽略，部分功能可能不可用）。：详情见字段。"
                                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                            ),
                            建议="若需要订阅/投递/任务功能，请确保 SQLite 数据目录可写。",
                            exc=e,
                        )
                    request.app.state.crawler_db_pool = pool
                except SQLiteUnavailable:
                    pool = None
        except Exception:
            pool = None
        try:
            from crawler.config import load_crawler_config
            from settings.runtime import get_settings

            s = get_settings()
            cfg = load_crawler_config()
            hint = {
                "APP_ROLE": str(getattr(s, "APP_ROLE", "") or ""),
                "CRAWLER_ENABLED": bool(getattr(cfg, "enabled", False)),
                "CRAWLER_DB_PATH_set": bool(str(getattr(cfg, "db_path", "") or "").strip()),
                "tip": "确保 APP_ROLE=all/worker 且 CRAWLER_DB_PATH 指向可写 SQLite 文件；否则 crawler 无法创建连接池。",
            }
        except Exception as e:
            biz.warn(
                "⚠️ crawler DB pool 未就绪：无法读取详细自检信息。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                建议="请检查是否启动了 worker 角色，以及 CRAWLER_DB_PATH / SQLite 文件权限是否可用。",
                exc=e,
            )
            hint = {"tip": "crawler DB pool 未就绪：请检查是否启动了 worker 角色，以及 CRAWLER_DB_PATH / SQLite 文件权限是否可用。"}
        raise HTTPException(status_code=503, detail={"error": "crawler DB pool not ready", "hint": hint})
    return pool


async def _maybe_await(value: Any) -> Any:
    return await value if isawaitable(value) else value


async def _pool_table_exists(pool: Any, *, schema: str, table: str) -> bool:
    schema_name = str(schema or "").strip() or "crawler"
    table_name = str(table or "").strip()
    if not pool or not table_name:
        return False
    try:
        row = await pool.fetchone_optional(
            f"""
            SELECT 1 AS ok
            FROM {schema_name}.sqlite_master
            WHERE type='table' AND name=$1
            LIMIT 1
            """,
            table_name,
        )
        return bool(row)
    except Exception as e:
        biz.warn(
            "crawler 数据表存在性检查失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            schema=schema_name,
            table=table_name,
            exc=e,
        )
        return False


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


def _load_web_access_report(request: Request) -> dict[str, Any]:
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
        suppress(site="services/crawler/usecases:load_web_access_report", exc=exc, logger=biz, fallback=None)
        return _empty_web_access_report()
    return report


def load_crawler_config_snapshot() -> dict[str, Any]:
    cfg0 = _load_ui_config()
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
        suppress(site="services/crawler/usecases:load_crawler_config_snapshot", exc=exc, logger=biz, fallback=None)
        snapshot["db_ok"] = False
    return snapshot


def query_db_health(config_snapshot: dict[str, Any]) -> dict[str, Any]:
    path = str(config_snapshot.get("db_path") or "")
    masked = _mask_db_path(path)
    return {"ok": bool(config_snapshot.get("db_ok")), "path_masked": masked, "path": masked}


async def query_cd2_health(config_snapshot: dict[str, Any], *, db_health: dict[str, Any]) -> dict[str, Any]:
    if not bool(config_snapshot.get("enabled_cd2")) or not bool(db_health.get("ok")):
        return {"cd2_ok": False}
    try:
        from integrations.cd2_client import Cd2Client, Cd2Config

        ccfg = config_snapshot.get("ccfg")
        if ccfg is None:
            return {"cd2_ok": False}
        cli = Cd2Client(
            Cd2Config(
                mode=str(getattr(ccfg, "deliver_cd2_mode", "cloudapi") or "cloudapi").strip() or "cloudapi",
                base_url=str(getattr(ccfg, "deliver_cd2_base_url", "") or getattr(ccfg, "deliver_cd2_url", "") or "").strip(),
                username=str(getattr(ccfg, "deliver_cd2_username", "") or "").strip(),
                password=str(getattr(ccfg, "deliver_cd2_password", "") or "").strip(),
                grpc_addr=str(getattr(ccfg, "deliver_cd2_grpc_addr", "") or "").strip(),
                token=str(getattr(ccfg, "deliver_cd2_token", "") or getattr(ccfg, "deliver_cd2_api_key", "") or "").strip(),
                auto_mkdir=False,
            )
        )
        result = await cli.verify()
        return {"cd2_ok": bool(result.get("ok")) if isinstance(result, dict) else True}
    except (ExternalServiceError, OSError, ValueError) as exc:
        suppress(site="services/crawler/usecases:query_cd2_health", exc=exc, logger=biz, fallback=None)
        return {"cd2_ok": False}


async def query_circuit_status() -> dict[str, Any]:
    try:
        from crawler.utils.circuit_breaker import get_global_circuit_breaker_status

        status_map = await get_global_circuit_breaker_status()
        rows: list[dict[str, Any]] = []
        for row in status_map.values():
            entry = dict(row or {})
            entry["fails"] = _as_int(entry.get("fails"))
            entry["cool_down_left_s"] = _as_float(entry.get("cool_down_left_s"))
            entry["is_open"] = bool(entry.get("is_open"))
            rows.append(entry)
        rows.sort(key=lambda row: (0 if bool(row.get("is_open")) else 1, -_as_int(row.get("fails")), -_as_float(row.get("cool_down_left_s"))))
    except Exception as exc:
        suppress(site="services/crawler/usecases:query_circuit_status", exc=exc, logger=biz, fallback=None)
        rows = []
    return {
        "rows": rows,
        "hosts": [
            {
                "key": str(row.get("key") or ""),
                "host": str(row.get("host") or ""),
                "fails": _as_int(row.get("fails")),
                "is_open": bool(row.get("is_open")),
                "cool_down_left_s": round(_as_float(row.get("cool_down_left_s")), 2),
            }
            for row in rows[:5]
        ],
        "open_hosts": sum(1 for row in rows if bool(row.get("is_open"))),
        "max_failures": max([_as_int(row.get("fails")) for row in rows], default=0),
        "max_cool_down_left_s": round(max([_as_float(row.get("cool_down_left_s")) for row in rows], default=0.0), 2),
    }


async def query_subscription_status(pool: Any, *, cron_expr: str) -> dict[str, Any]:
    return await _query_subscription_status(
        pool,
        cron_expr=cron_expr,
        pool_table_exists=_pool_table_exists,
        as_int=_as_int,
        suppress_func=suppress,
        logger=biz,
    )


async def query_queue_status(pool: Any) -> dict[str, Any]:
    return await _query_queue_status(
        pool,
        pool_table_exists=_pool_table_exists,
        as_int=_as_int,
        suppress_func=suppress,
        logger=biz,
    )


def build_status_response(
    *,
    config_snapshot: dict[str, Any],
    db_health: dict[str, Any],
    cd2_health: dict[str, Any],
    circuit_status: dict[str, Any],
    web_access_report: dict[str, Any],
    subscription_status: dict[str, Any],
    queue_status: dict[str, Any],
) -> dict[str, Any]:
    return _build_status_response(
        config_snapshot=config_snapshot,
        db_health=db_health,
        cd2_health=cd2_health,
        circuit_status=circuit_status,
        web_access_report=web_access_report,
        subscription_status=subscription_status,
        queue_status=queue_status,
        resp_ok=_resp_ok,
    )


def parse_items_query(
    *,
    limit: int = 50,
    offset: int = 0,
    cursor: str = "",
    q: str = "",
    source: str = "",
    section: str = "",
    status: str = "",
    range: str = "all",
    sort: str = "newest",
) -> dict[str, Any]:
    return _parse_items_query(
        limit=limit,
        offset=offset,
        cursor=cursor,
        q=q,
        source=source,
        section=section,
        status=status,
        range=range,
        sort=sort,
    )


def map_item_row(row: dict[str, Any]) -> dict[str, Any]:
    return _map_item_row(row)


async def query_items_page(pool: Any, *, query: dict[str, Any], has_tasks: bool) -> dict[str, Any]:
    return await _query_items_page(pool, query=query, has_tasks=has_tasks)


def build_items_response(page: dict[str, Any], *, query: dict[str, Any]) -> dict[str, Any]:
    return _build_items_response(page, query=query, resp_ok=_resp_ok)


class CrawlerAdminUsecase:
    def __init__(self, request: Request):
        self.request = request

    @staticmethod
    def _parse_item_id(item_id: Any) -> int:
        """统一将 item_id 转为 int，避免数据库参数类型错误。"""
        try:
            return int(str(item_id).strip())
        except Exception as e:
            raise ValueError(f"invalid item_id: {item_id!r}") from e

    async def _table_exists(self, pool, *, schema: str, table: str) -> bool:
        return await _pool_table_exists(pool, schema=schema, table=table)

    async def _delivery_tasks_table_exists(self, pool) -> bool:
        """Check whether crawler.crawler_delivery_tasks exists.

        We rely on this table for deliver queue + admin task list. When missing,
        deliver should fail fast with a clear message instead of "fake success".
        """
        return await _pool_table_exists(pool, schema="crawler", table="crawler_delivery_tasks")

    def _handler_context(self):
        return self._runtime_bootstrap().handler_context()

    def _runtime_bootstrap(self) -> CrawlerRuntimeBootstrap:
        return CrawlerRuntimeBootstrap(
            request=self.request,
            get_pool=_get_pool,
            resp_ok=_resp_ok,
            resp_err=_resp_err,
            maybe_await=_maybe_await,
            read_overrides=_read_overrides,
            write_overrides=_write_overrides,
            deep_merge=_deep_merge,
            sanitize_ui_config_tree=_sanitize_ui_config_tree,
            load_ui_config=_load_ui_config,
            default_config_from_env=_default_config_from_env,
            load_crawler_config_snapshot=load_crawler_config_snapshot,
            query_db_health=query_db_health,
            load_web_access_report=_load_web_access_report,
            query_cd2_health=query_cd2_health,
            query_circuit_status=query_circuit_status,
            query_subscription_status=query_subscription_status,
            query_queue_status=query_queue_status,
            build_status_response=build_status_response,
            fallback_cron_expr=lambda: env_str("CRAWLER_SUBS_CRON", "*/2 * * * *").strip() or "*/2 * * * *",
            logger=biz,
            parse_item_id=self._parse_item_id,
            delivery_tasks_table_exists=self._delivery_tasks_table_exists,
            parse_items_query=parse_items_query,
            items_query_error_cls=ItemsQueryError,
            query_items_page=query_items_page,
            map_item_row=map_item_row,
            build_items_response=build_items_response,
            utc_now=utc_now,
        )

    def _handler_common(self) -> dict[str, Any]:
        context = self._handler_context()
        return {
            "context": context,
            "request": context.request,
            "get_pool": context.get_pool,
            "resp_ok": context.resp_ok,
            "resp_err": context.resp_err,
        }

    def _delivery_handler_deps(self) -> dict[str, Any]:
        deps = self._handler_common()
        deps.update(
            {
                "delivery_tasks_table_exists": self._delivery_tasks_table_exists,
                "parse_item_id": self._parse_item_id,
            }
        )
        return deps

    def _home_handler_deps(self) -> dict[str, Any]:
        deps = self._handler_common()
        deps.update(
            {
                "now_ts": _now_ts,
                "home_cache": _HOME_CACHE,
                "home_cache_ttl_s": _HOME_CACHE_TTL_S,
                "utc_now": utc_now,
            }
        )
        return deps

    def _config_handler_deps(self) -> dict[str, Any]:
        bootstrap = self._runtime_bootstrap()
        return {
            "context": bootstrap.handler_context(),
            "config_service": bootstrap.config_service(),
        }

    def _status_service(self):
        return self._runtime_bootstrap().status_service()

    def _query_service(self):
        return self._runtime_bootstrap().query_service()

    def _plan_service(self):
        return self._runtime_bootstrap().plan_service()

    def _subscription_service(self):
        return self._runtime_bootstrap().subscription_service()

    def _delivery_service(self):
        return self._runtime_bootstrap().delivery_service()

    def _run_service(self):
        return self._runtime_bootstrap().run_service()

    def _query_handler_deps(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "query_service": self._query_service(),
        }

    # -------- plans (Step2 PR1) --------
    async def list_plans(self) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.list_plans(plan_service=self._plan_service())

    async def create_plan(self, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.create_plan(plan_service=self._plan_service(), body=body)

    async def update_plan(self, plan_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.update_plan(plan_service=self._plan_service(), plan_id=plan_id, patch=patch)

    async def delete_plan(self, plan_id: str) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.delete_plan(plan_service=self._plan_service(), plan_id=plan_id)

    async def apply_plan(self, plan_id: str) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.apply_plan(plan_service=self._plan_service(), plan_id=plan_id)

    # -------- subscriptions --------
    async def subscribe(self, *, user: str, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscribe(subscription_service=self._subscription_service(), user=user, body=body)

    async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.deliver_item(delivery_service=self._delivery_service(), item_id=item_id, body=body)

    # -------- status/health/home --------

    async def status(self) -> dict[str, Any]:
        """简化版配置状态（UI 侧边栏用）。

        返回管理页状态卡片所需信息：采集服务可用性、数据库、Cron、投递、熔断统计。
        """
        biz.info("🧭 查询采集服务状态（UI）")
        return await self._status_service().status()

    async def health(self) -> dict[str, Any]:
        """Health info for admin crawler page.

        Reuse dashboard service aggregation instead of a legacy helper.
        """
        from core.logging import get_trace_id
        from services.dashboard.usecases import DashboardUsecase

        trace_id = get_trace_id() or ""
        uc = DashboardUsecase(logger=biz)
        # keep UI-compatible payload
        return await uc.get_services(app=self.request.app, refresh=False, trace_id=trace_id)

    async def home_json(self, range: str = "all") -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.home_json(range=range, **self._home_handler_deps())

    # -------- controls/tests --------
    async def run_once(self) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.run_once(run_service=self._run_service())

    async def run_plan_once(self, *, plan_id: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.run_plan_once(run_service=self._run_service(), plan_id=plan_id)

    async def list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.list_runs(run_service=self._run_service(), plan_id=plan_id, limit=limit, offset=offset)

    async def get_run(self, *, run_id: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.get_run(run_service=self._run_service(), run_id=run_id)

    async def list_run_jobs(self, *, run_id: str, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.list_run_jobs(run_service=self._run_service(), run_id=run_id, limit=limit, offset=offset)

    async def validate_cron(self, expr: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.validate_cron(run_service=self._run_service(), expr=expr)

    async def test_115(self, cookie: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.test_115(run_service=self._run_service(), cookie=cookie)

    async def test_cd2(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.test_cd2(run_service=self._run_service(), cfg=cfg)

    async def cleanup(self, days: int = 30) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.cleanup(run_service=self._run_service(), days=days)

    # -------- data queries --------
    async def list_subscriptions(self) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.list_subscriptions(subscription_service=self._subscription_service())

    async def delete_subscription(self, sub_id: str) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.delete_subscription(subscription_service=self._subscription_service(), sub_id=sub_id)

    async def update_subscription(
        self,
        sub_id: str,
        *,
        name: str | None = None,
        deliver_to: str | None = None,
        save_path: str | None = None,
        deliver_targets: list[str] | None = None,
        save_paths: dict[str, str] | None = None,
        notify_enabled: bool | None = None,
        rule: dict[str, Any] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.update_subscription(
            subscription_service=self._subscription_service(),
            sub_id=sub_id,
            name=name,
            deliver_to=deliver_to,
            save_path=save_path,
            deliver_targets=deliver_targets,
            save_paths=save_paths,
            notify_enabled=notify_enabled,
            rule=rule,
            enabled=enabled,
        )

    # -------- subscription scans (PR3) --------
    async def subscription_scan_status(self) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscription_scan_status(subscription_service=self._subscription_service())

    async def subscription_scan_now(self) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscription_scan_now(subscription_service=self._subscription_service())

    async def subscription_run_now(self, *, sub_id: str) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscription_run_now(subscription_service=self._subscription_service(), sub_id=sub_id)

    async def list_subscription_scans(self, *, subscription_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.list_subscription_scans(
            subscription_service=self._subscription_service(),
            subscription_id=subscription_id,
            limit=limit,
            offset=offset,
        )

    async def get_subscription_scan(self, *, scan_id: str) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.get_subscription_scan(subscription_service=self._subscription_service(), scan_id=scan_id)

    async def list_subscription_scan_tasks(self, *, scan_id: str, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.list_subscription_scan_tasks(
            subscription_service=self._subscription_service(),
            scan_id=scan_id,
            limit=limit,
            offset=offset,
        )

    async def meta(self) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.meta(**self._query_handler_deps())

    async def items(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        cursor: str = "",
        q: str = "",
        source: str = "",
        section: str = "",
        status: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.items(
            limit=limit,
            offset=offset,
            cursor=cursor,
            q=q,
            source=source,
            section=section,
            status=status,
            range=range,
            sort=sort,
            **self._query_handler_deps(),
        )

    async def item_detail(self, item_id: int | str) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.item_detail(item_id=item_id, **self._query_handler_deps())

    async def cover(self, item_id: int | str) -> Any:
        from services.crawler import item_handlers

        return await item_handlers.cover(item_id=item_id, **self._query_handler_deps())

    async def tasks(self, limit: int = 50, offset: int = 0, status: str = "", deliver_to: str = "") -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.tasks(limit=limit, offset=offset, status=status, deliver_to=deliver_to, **self._query_handler_deps())

    async def retry_task(self, task_id: str) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.retry_task(delivery_service=self._delivery_service(), task_id=task_id)

    async def retry_failed(self, limit: int = 200) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.retry_failed(delivery_service=self._delivery_service(), limit=limit)

    async def logs(self, limit: int = 200) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.logs(limit=limit, **self._query_handler_deps())

    # -------- config --------
    async def config_get(self) -> dict[str, Any]:
        from services.crawler import config_handlers

        return await config_handlers.config_get(**self._config_handler_deps())

    async def config_update(self, patch: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import config_handlers

        return await config_handlers.config_update(patch=patch, **self._config_handler_deps())
