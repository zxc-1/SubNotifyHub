"""Admin routes: Unified configuration API.

This module implements the unified config endpoints used by the *通知与推送设置*
page (templates/pages/admin_config.html + static/js/config.js).

Endpoints:
  - GET  /admin/api/config/get  : fetch all config groups and status
  - POST /admin/api/config/save : save config changes (with rollback on reload error)

The unit tests patch several symbols from this module (get_settings, load_env_file,
reload_settings, _apply_runtime_settings), so we explicitly re-export those
symbols from admin.routes_base and reference them via this module namespace.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional

import core.storage as storage
import forward_bridge.http_client
from core.cache.persist_cache import kv_cache_get_json
from core.http import get_http_client
from services.admin_config.field_registry import (
    build_default_mapping,
    build_env_key_mapping,
    build_sensitive_field_pairs,
    resolve_restart_required_keys,
)
from services.admin_config.usecases import AdminConfigUsecase
from services.cloud115 import usecases as cloud115_uc
from services.mediahelp import usecases as mediahelp_uc

from . import routes_base as _routes_base

# ---------------------------------------------------------------------------
# Router + re-exports (required by tests)
# ---------------------------------------------------------------------------

router = _routes_base.APIRouter()

Request = _routes_base.Request
Depends = _routes_base.Depends
JSONResponse = _routes_base.JSONResponse

logger = _routes_base.logger
log_fetch = _routes_base.log_fetch
log_ok = _routes_base.log_ok
log_run = _routes_base.log_run
get_trace_id = _routes_base.get_trace_id

ENV_PATH = _routes_base.ENV_PATH

get_admin_user = _routes_base.get_admin_user

# These are patched in tests; keep them as module-level symbols.
get_settings = _routes_base.get_settings
reload_settings = _routes_base.reload_settings
load_env_file = _routes_base.load_env_file
_apply_runtime_settings = _routes_base._apply_runtime_settings
mask_sensitive = _routes_base.mask_sensitive
_is_ui_inline_hint_text = _routes_base._is_ui_inline_hint_text
restart_required_keys = _routes_base.restart_required_keys


_field_env_key_mapping: Dict[str, Dict[str, str]] = build_env_key_mapping()
_field_default_mapping: Dict[str, Dict[str, Any]] = build_default_mapping()
_sensitive_field_pairs = build_sensitive_field_pairs()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_str(s: Any, attr: str, default: str = "") -> str:
    try:
        return str(getattr(s, attr, default) or default)
    except (AttributeError, TypeError):
        return default


def _get_int(s: Any, attr: str, default: int = 0) -> int:
    try:
        return int(getattr(s, attr, default) or default)
    except (AttributeError, TypeError, ValueError):
        return default


def _get_float(s: Any, attr: str, default: float = 0.0) -> float:
    try:
        return float(getattr(s, attr, default) or default)
    except (AttributeError, TypeError, ValueError):
        return default


def _get_bool(s: Any, attr: str, default: bool = False) -> bool:
    try:
        return bool(getattr(s, attr, default))
    except (AttributeError, TypeError):
        return default


def _parse_int_list(v: Any) -> List[int]:
    if v is None:
        return []
    if isinstance(v, list):
        out: List[int] = []
        for x in v:
            try:
                out.append(int(x))
            except (TypeError, ValueError):
                continue
        return out
    s = str(v).strip()
    if not s:
        return []
    out2: List[int] = []
    for part in s.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out2.append(int(part))
        except (TypeError, ValueError):
            continue
    return out2


def _field_default(section: str, field_name: str, fallback: Any) -> Any:
    return _field_default_mapping.get(section, {}).get(field_name, fallback)


# ---------------------------------------------------------------------------
# HDHive accounts helpers (UI friendly; password never returned)
# ---------------------------------------------------------------------------


def _parse_hdhive_accounts_raw(raw: str) -> list[dict]:
    """Parse HDHIVE_ACCOUNTS raw JSON.

    - Accepts JSON list or dict.
    - Returns list[dict] (best-effort).

    Any parse error will be logged (no silent swallow).
    """

    raw0 = str(raw or "").strip()
    if not raw0:
        return []

    try:
        data = json.loads(raw0)
    except Exception as e:
        logger.warn_once(
            "⚠️ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 不是合法 JSON，将按未配置处理（仅支持多账号；这会导致签到无法运行）。建议：检查是否是 JSON 数组格式。",
            key="admin:hdhive_accounts_parse_error",
            配置项="HDHIVE_ACCOUNTS",
            样例=(raw0[:120] + ("…" if len(raw0) > 120 else "")),
            错误类型=type(e).__name__,
            trace_id=get_trace_id(),
            exc_info=True,
        )
        return []

    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        bad = [x for x in data if not isinstance(x, dict)]
        if bad:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：账号列表中存在非对象条目，已跳过（不影响其他账号）。建议：确保每个条目都是 {username,password,remark}。",
                key="admin:hdhive_accounts_list_item_not_object",
                配置项="HDHIVE_ACCOUNTS",
                实际条目数=len(data),
                非对象条目数=len(bad),
                trace_id=get_trace_id(),
            )
        return [x for x in data if isinstance(x, dict)]

    logger.warn_once(
        "⚠️ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 的 JSON 结构不是对象/数组，将按未配置处理。建议：使用 JSON 数组，例如 [{'username': 'a', 'password': 'b'}]。",
        key="admin:hdhive_accounts_bad_shape",
        配置项="HDHIVE_ACCOUNTS",
        实际类型=type(data).__name__,
        trace_id=get_trace_id(),
    )
    return []


def _hdhive_accounts_for_ui(settings: Any) -> list[dict]:
    """Return HDHive accounts for UI rendering (never include password)."""

    raw = _get_str(settings, "HDHIVE_ACCOUNTS")
    items = _parse_hdhive_accounts_raw(raw)
    out: list[dict] = []
    for it in items:
        u = str(it.get("username") or it.get("user") or "").strip()
        if not u:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：发现缺少用户名的账号条目，已跳过。建议：每个条目必须包含 username 字段。",
                key="admin:hdhive_accounts_missing_username_ui",
                配置项="HDHIVE_ACCOUNTS",
                trace_id=get_trace_id(),
            )
            continue
        remark = str(it.get("remark") or it.get("note") or "").strip()
        p = str(it.get("password") or it.get("pass") or "").strip()
        item = {"username": u, "remark": remark, "has_password": bool(p)}
        try:
            lc = kv_cache_get_json(f"hdhive:checkin:last:{u}")
        except Exception:
            lc = None
        if isinstance(lc, dict) and lc:
            # best-effort: include last check-in info for UI
            item["last_checkin"] = lc
        out.append(item)
    return out


def _merge_hdhive_accounts(*, old_raw: str, incoming: Any, user: str = "") -> Optional[str]:
    """Merge UI accounts payload into stored HDHIVE_ACCOUNTS.

    UI payload shape (recommended):
      - list[dict] with fields: username, remark(optional), password(optional)

    Merge rules:
      - username is the identity key
      - if incoming.password is empty/missing: keep old password (if exists)
      - if after merge an account still has no password: drop it and log warning
      - if incoming list is empty: store []（清空账号列表=禁用签到）

    This function logs any abnormal situation (no silent swallow).
    """

    old_items = _parse_hdhive_accounts_raw(old_raw)
    old_map: dict[str, dict[str, str]] = {}
    for it in old_items:
        u = str(it.get("username") or it.get("user") or "").strip()
        if not u:
            continue
        old_map[u] = {
            "password": str(it.get("password") or it.get("pass") or "").strip(),
            "remark": str(it.get("remark") or it.get("note") or "").strip(),
        }

    # Accept dict as a convenience (treat as single item)
    if isinstance(incoming, dict):
        incoming_items = [incoming]
    elif isinstance(incoming, list):
        incoming_items = incoming
    elif incoming is None:
        incoming_items = []
    else:
        logger.warn(
            "⚠️ 保存 HDHive 多账号失败：提交的数据结构不正确，将忽略本次多账号更新。建议：刷新页面后重试。",
            用户=user or None,
            实际类型=type(incoming).__name__,
            trace_id=get_trace_id(),
        )
        return str(old_raw or "").strip() or None

    if len(incoming_items) == 0:
        # Clear accounts -> disable all accounts
        return "[]"

    out: list[dict] = []
    seen: set[str] = set()

    for it in incoming_items:
        if not isinstance(it, dict):
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现非对象条目，已跳过。建议：检查导入/编辑数据格式。",
                key="admin:hdhive_accounts_item_not_dict",
                trace_id=get_trace_id(),
                实际类型=type(it).__name__,
            )
            continue
        u = str(it.get("username") or "").strip()
        if not u:
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现缺少用户名的条目，已跳过。建议：每个账号必须填写用户名。",
                key="admin:hdhive_accounts_missing_username",
                trace_id=get_trace_id(),
            )
            continue
        if u in seen:
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现重复用户名条目，将保留第一条并忽略后续重复。建议：检查是否重复导入/粘贴；如确实需要多账号请确保用户名唯一。",
                key="admin:hdhive_accounts_duplicate_username",
                用户名=u,
                trace_id=get_trace_id(),
            )
            continue
        seen.add(u)

        remark = str(it.get("remark") or "").strip()
        new_p = str(it.get("password") or "").strip()
        if not new_p:
            new_p = str((old_map.get(u) or {}).get("password") or "").strip()

        if not new_p:
            logger.warn(
                "⚠️ 保存 HDHive 多账号：账号缺少密码，已跳过该账号（避免运行时签到失败）。建议：编辑账号补充密码后再保存。",
                用户=user or None,
                用户名=u,
                trace_id=get_trace_id(),
            )
            continue

        out.append({"username": u, "password": new_p, "remark": remark})

    if not out:
        logger.fail(
            "❌ 保存 HDHive 多账号失败：提交的账号列表全部无效（可能缺少用户名/密码），已保持原多账号配置不变。建议：检查每个账号是否都有用户名+密码后再保存。",
            用户=user or None,
            trace_id=get_trace_id(),
        )
        return str(old_raw or "").strip()

    return json.dumps(out, ensure_ascii=False)


# Env keys that should be stored as JSON arrays (canonical form).
_LIST_ENV_KEYS_INT = {"TG_BOT_ALLOWED_USER_IDS"}
_LIST_ENV_KEYS_STR = {"WEBHOOK_ALLOWED_IPS"}


def _to_env_value(value: Any, *, env_key: str) -> Optional[str]:
    """Convert JSON payload values into .env string values.

    - bool -> "1"/"0"
    - list/tuple -> JSON array string (canonical)
    - int/float -> normalized string
    - None -> None (delete key)
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    # Canonical list storage: JSON array string.
    if env_key in _LIST_ENV_KEYS_INT:
        return json.dumps(_parse_int_list(value), ensure_ascii=False)

    if env_key in _LIST_ENV_KEYS_STR:
        if isinstance(value, (list, tuple, set)):
            items = [str(x).strip() for x in value if str(x).strip()]
        else:
            raw = str(value or "").strip()
            items = [s.strip() for s in raw.split(",") if s.strip()] if raw else []
        return json.dumps(items, ensure_ascii=False)

    if isinstance(value, (list, tuple, set)):
        return json.dumps(list(value), ensure_ascii=False)
    return str(value)


def _mask_if_needed(group: str, field: str, raw: str) -> str:
    if (group, field) in _sensitive_field_pairs:
        return mask_sensitive(raw)
    return raw


def _build_config(settings: Any) -> Dict[str, Dict[str, Any]]:
    def _get_list_str(s: Any, attr: str) -> list[str]:
        v = getattr(s, attr, None)
        if v is None:
            return []
        if isinstance(v, (list, tuple, set)):
            return [str(x).strip() for x in v if str(x).strip()]
        raw = str(v).strip()
        if not raw:
            return []
        # Prefer JSON array
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
        except Exception:
            # 兼容：不是 JSON 数组时回退为逗号分隔（旧格式）。
            logger.warn_once(
                "⚠️ 配置列表解析：值不是 JSON 数组，将按逗号分隔解析（兼容旧格式）。无需操作。",
                key=f"admin:config_list_non_json:{attr}",
                配置项=attr,
                exc_info=True,
            )
        # Legacy: comma-separated
        return [p.strip() for p in raw.split(",") if p.strip()]

    def _get_list_int(s: Any, attr: str) -> list[int]:
        return _parse_int_list(getattr(s, attr, None))

    return {
        "settings": {
            "emby_base_url": _get_str(
                settings,
                "EMBY_BASE_URL",
                _field_default("settings", "emby_base_url", ""),
            ),
            "emby_api_key": _mask_if_needed(
                "settings",
                "emby_api_key",
                _get_str(settings, "EMBY_API_KEY", _field_default("settings", "emby_api_key", "")),
            ),
            "emby_wait_image": _get_bool(
                settings,
                "EMBY_WAIT_FOR_IMAGE_ENABLED",
                _field_default("settings", "emby_wait_image", True),
            ),
            "emby_wait_image_max": _get_int(
                settings,
                "EMBY_WAIT_FOR_IMAGE_MAX_WAIT",
                _field_default("settings", "emby_wait_image_max", 15),
            ),
            "emby_cover_probe_images": _get_bool(
                settings,
                "EMBY_COVER_PROBE_IMAGES_ENABLED",
                _field_default("settings", "emby_cover_probe_images", True),
            ),
            "covers_fast_probe": _get_bool(
                settings,
                "COVERS_FAST_PROBE_ENABLED",
                _field_default("settings", "covers_fast_probe", True),
            ),
            "covers_fast_probe_budget_ms": _get_int(
                settings,
                "COVERS_FAST_PROBE_BUDGET_MS",
                _field_default("settings", "covers_fast_probe_budget_ms", 350),
            ),
            "tmdb_api_key": _mask_if_needed(
                "settings",
                "tmdb_api_key",
                _get_str(settings, "TMDB_API_KEY", _field_default("settings", "tmdb_api_key", "")),
            ),
            "webhook_secret": _mask_if_needed(
                "settings",
                "webhook_secret",
                _get_str(settings, "WEBHOOK_SECRET", _field_default("settings", "webhook_secret", "")),
            ),
            "webhook_allowed_ips": _get_list_str(settings, "WEBHOOK_ALLOWED_IPS"),
            "webhook_trust_proxy": _get_bool(
                settings,
                "WEBHOOK_TRUST_PROXY_HEADERS",
                _field_default("settings", "webhook_trust_proxy", False),
            ),
        },
        "notifier": {
            "notifier_types": _get_str(
                settings,
                "NOTIFIER_TYPES",
                _field_default("notifier", "notifier_types", ""),
            ),
            "notifier_queue_size": _get_int(
                settings,
                "NOTIFIER_MAX_QUEUE_SIZE",
                _field_default("notifier", "notifier_queue_size", 800),
            ),
            "notifier_concurrency": _get_int(
                settings,
                "NOTIFIER_WORKER_CONCURRENCY",
                _field_default("notifier", "notifier_concurrency", 3),
            ),
            "notifier_timeout": _get_float(
                settings,
                "NOTIFIER_TIMEOUT",
                _field_default("notifier", "notifier_timeout", 15.0),
            ),
            "notifier_enqueue_timeout": _get_float(
                settings,
                "NOTIFIER_ENQUEUE_TIMEOUT",
                _field_default("notifier", "notifier_enqueue_timeout", 2.0),
            ),
            "notifier_parallel": _get_bool(
                settings,
                "NOTIFIER_PARALLEL",
                _field_default("notifier", "notifier_parallel", False),
            ),
            "notifier_require_all": _get_bool(
                settings,
                "NOTIFIER_REQUIRE_ALL",
                _field_default("notifier", "notifier_require_all", True),
            ),
            "notifier_dry_run": _get_bool(
                settings,
                "NOTIFIER_DRY_RUN",
                _field_default("notifier", "notifier_dry_run", False),
            ),
            "notifier_max_retry": _get_int(
                settings,
                "NOTIFIER_MAX_RETRY",
                _field_default("notifier", "notifier_max_retry", 3),
            ),
            "notifier_backoff_base": _get_float(
                settings,
                "NOTIFIER_RETRY_BACKOFF_BASE",
                _field_default("notifier", "notifier_backoff_base", 2.0),
            ),
            "notifier_backoff_max": _get_float(
                settings,
                "NOTIFIER_RETRY_BACKOFF_MAX",
                _field_default("notifier", "notifier_backoff_max", 60.0),
            ),
            "notifier_jitter": _get_float(
                settings,
                "NOTIFIER_RETRY_JITTER",
                _field_default("notifier", "notifier_jitter", 0.1),
            ),
            "notifier_agg_window": _get_float(
                settings,
                "NOTIFIER_AGGREGATE_WINDOW",
                _field_default("notifier", "notifier_agg_window", 30.0),
            ),
            "notifier_agg_max": _get_int(
                settings,
                "NOTIFIER_AGGREGATE_MAX_ITEMS",
                _field_default("notifier", "notifier_agg_max", 20),
            ),
            "episode_dedup_strategy": _get_str(
                settings,
                "EPISODE_DEDUP_STRATEGY",
                _field_default("notifier", "episode_dedup_strategy", "series"),
            ),
            "dedup_ttl": _get_int(
                settings,
                "DEDUP_TTL_SECONDS",
                _field_default("notifier", "dedup_ttl", 600),
            ),
            "dedup_max_size": _get_int(
                settings,
                "DEDUP_MAX_SIZE",
                _field_default("notifier", "dedup_max_size", 5000),
            ),
            "dedup_persistent": _get_bool(
                settings,
                "DEDUP_PERSISTENT",
                _field_default("notifier", "dedup_persistent", False),
            ),
        },
        "telegram": {
            "bot_token": _mask_if_needed(
                "telegram",
                "bot_token",
                _get_str(settings, "TG_BOT_TOKEN", _field_default("telegram", "bot_token", "")),
            ),
            "chat_id": _get_str(settings, "TG_CHAT_ID", _field_default("telegram", "chat_id", "")),
            "bot_mode": _get_str(settings, "TG_BOT_MODE", _field_default("telegram", "bot_mode", "polling")),
            "poll_timeout": _get_int(
                settings,
                "TG_BOT_POLL_TIMEOUT",
                _field_default("telegram", "poll_timeout", 20),
            ),
            "inbound_enabled": _get_bool(
                settings,
                "TG_BOT_INBOUND_ENABLED",
                _field_default("telegram", "inbound_enabled", False),
            ),
            "outbox_enabled": _get_bool(
                settings,
                "TG_BOT_OUTBOX_ENABLED",
                _field_default("telegram", "outbox_enabled", True),
            ),
            "allowed_user_ids": _get_list_int(settings, "TG_BOT_ALLOWED_USER_IDS"),
            "webhook_secret": _mask_if_needed(
                "telegram",
                "webhook_secret",
                _get_str(settings, "TG_BOT_WEBHOOK_SECRET", _field_default("telegram", "webhook_secret", "")),
            ),
        },
        "cloud115": {
            "cookie": _mask_if_needed(
                "cloud115",
                "cookie",
                _get_str(settings, "CLOUD115_COOKIE", _field_default("cloud115", "cookie", "")),
            ),
            "qr_app": _get_str(settings, "CLOUD115_QR_APP", _field_default("cloud115", "qr_app", "")),
            "dup_mode": _get_str(settings, "CLOUD115_DUP_MODE", _field_default("cloud115", "dup_mode", "")),
            "dup_window": _get_int(
                settings,
                "CLOUD115_DUP_WINDOW_MINUTES",
                _field_default("cloud115", "dup_window", 60),
            ),
            "health_enabled": _get_bool(
                settings,
                "CLOUD115_HEALTHCHECK_ENABLED",
                _field_default("cloud115", "health_enabled", False),
            ),
            "poll_on_submit": _get_bool(
                settings,
                "CLOUD115_POLL_ON_SUBMIT",
                _field_default("cloud115", "poll_on_submit", False),
            ),
        },
        "forward": {
            "enabled": _get_bool(
                settings,
                "FORWARD_BRIDGE_ENABLED",
                _field_default("forward", "enabled", True),
            ),
            "sub_cache_ttl": _get_int(
                settings,
                "FORWARD_BRIDGE_SUB_CACHE_TTL",
                _field_default("forward", "sub_cache_ttl", 300),
            ),
            "debug": _get_bool(
                settings,
                "FORWARD_BRIDGE_DEBUG",
                _field_default("forward", "debug", False),
            ),
            "season_filter": _get_bool(
                settings,
                "ENABLE_SEASON_FILTER",
                _field_default("forward", "season_filter", False),
            ),
            "allow_public_notify": _get_bool(
                settings,
                "FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY",
                _field_default("forward", "allow_public_notify", False),
            ),
            "token": _mask_if_needed(
                "forward",
                "token",
                _get_str(settings, "FORWARD_BRIDGE_TOKEN", _field_default("forward", "token", "")),
            ),
            "allow_no_token": _get_bool(
                settings,
                "FORWARD_BRIDGE_ALLOW_NO_TOKEN",
                _field_default("forward", "allow_no_token", True),
            ),
            "mediahelp_base": _get_str(
                settings,
                "MEDIAHELP_BASE",
                _field_default("forward", "mediahelp_base", ""),
            ),
            "mediahelp_username": _get_str(
                settings,
                "MEDIAHELP_LOGIN_USERNAME",
                _field_default("forward", "mediahelp_username", ""),
            ),
            "mediahelp_password": _mask_if_needed(
                "forward",
                "mediahelp_password",
                _get_str(
                    settings,
                    "MEDIAHELP_LOGIN_PASSWORD",
                    _field_default("forward", "mediahelp_password", ""),
                ),
            ),
        },
        "hdhive": {
            "hdhive_accounts": _hdhive_accounts_for_ui(settings),
            "checkin_enabled": _get_bool(
                settings,
                "HDHIVE_CHECKIN_ENABLED",
                _field_default("hdhive", "checkin_enabled", False),
            ),
            "checkin_schedule_mode": _get_str(
                settings,
                "HDHIVE_CHECKIN_SCHEDULE_MODE",
                _field_default("hdhive", "checkin_schedule_mode", "random"),
            ),
            "checkin_random_window_start": _get_str(
                settings,
                "HDHIVE_CHECKIN_RANDOM_WINDOW_START",
                _field_default("hdhive", "checkin_random_window_start", "08:00"),
            ),
            "checkin_random_window_end": _get_str(
                settings,
                "HDHIVE_CHECKIN_RANDOM_WINDOW_END",
                _field_default("hdhive", "checkin_random_window_end", "22:00"),
            ),
            "checkin_cron": _get_str(
                settings,
                "HDHIVE_CHECKIN_CRON",
                _field_default("hdhive", "checkin_cron", "5 9 * * *"),
            ),
            # runtime computed info (best-effort, may be empty)
            "checkin_next_run_at": "",
            "checkin_planned_for_date": "",
            "checkin_discovery_enabled": _get_bool(
                settings,
                "HDHIVE_CHECKIN_DISCOVERY_ENABLED",
                _field_default("hdhive", "checkin_discovery_enabled", True),
            ),
            "checkin_action_id_override": _get_str(
                settings,
                "HDHIVE_CHECKIN_ACTION_ID_OVERRIDE",
                _field_default("hdhive", "checkin_action_id_override", ""),
            ),
            "checkin_discovery_ttl_sec": _get_int(
                settings,
                "HDHIVE_CHECKIN_DISCOVERY_TTL_SEC",
                _field_default("hdhive", "checkin_discovery_ttl_sec", 30 * 86400),
            ),
        },
    }


def _build_status(settings: Any) -> Dict[str, bool]:
    emby_url = _get_str(settings, "EMBY_BASE_URL").strip()
    emby_key = _get_str(settings, "EMBY_API_KEY").strip()
    tg_token = _get_str(settings, "TG_BOT_TOKEN").strip()
    tg_chat = _get_str(settings, "TG_CHAT_ID").strip()
    tmdb_key = _get_str(settings, "TMDB_API_KEY").strip()
    cloud115_cookie = _get_str(settings, "CLOUD115_COOKIE").strip()

    emby_connected = bool(emby_url and emby_key)
    tg_connected = bool(tg_token and tg_chat)
    tmdb_configured = bool(tmdb_key)
    cloud115_configured = bool(cloud115_cookie)

    try:
        forward_ok = bool(forward_bridge.http_client.have_token())
    except Exception:
        forward_ok = False

    return {
        "emby_connected": emby_connected,
        "tg_connected": tg_connected,
        "tmdb_configured": tmdb_configured,
        "cloud115_configured": cloud115_configured,
        "forward_ok": forward_ok,
    }


def _iter_payload_fields(payload: Dict[str, Any]) -> Iterable[tuple[str, str, Any]]:
    """Yield (group, field, value) from payload; ignores invalid shapes."""
    for group, group_data in (payload or {}).items():
        if not isinstance(group, str):
            continue
        if not isinstance(group_data, dict):
            continue
        for field, value in group_data.items():
            if not isinstance(field, str):
                continue
            yield group, field, value


async def _fetch_hdhive_next_run() -> dict[str, Any] | None:
    from core.cache.persist_cache import kv_cache_get_json_async

    schedule = await kv_cache_get_json_async("hdhive:checkin:schedule")
    return schedule if isinstance(schedule, dict) else None


def _build_admin_config_usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=get_settings,
        config_builder=_build_config,
        status_builder=_build_status,
        next_run_fetcher=_fetch_hdhive_next_run,
        env_loader=lambda: load_env_file(ENV_PATH) or {},
        env_updater=lambda changes, verify: storage.update_env_file(changes, verify=verify),
        reload_settings_fn=reload_settings,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=_iter_payload_fields,
        config_key_mapping=_field_env_key_mapping,
        value_encoder=_to_env_value,
        inline_hint_checker=_is_ui_inline_hint_text,
        hdhive_merger=_merge_hdhive_accounts,
        restart_keys_resolver=resolve_restart_required_keys,
        env_path=ENV_PATH,
        route_logger=logger,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/admin/api/config/get", response_class=JSONResponse)
async def admin_config_all(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Return all configuration data in a unified response."""
    data = await _build_admin_config_usecase().build_unified_config()
    return {"ok": True, **data}


@router.post("/admin/api/config/save", response_class=JSONResponse)
async def save_admin_config(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Persist unified config changes into .env and hot-reload runtime."""

    payload = await request.json()
    return await _build_admin_config_usecase().save_unified_config(payload, app=getattr(request, "app", None), user=user)


# Backward-compatible alias (older code might still import this name).
admin_config_save = save_admin_config


@router.post("/admin/api/config/test/emby", response_class=JSONResponse)
async def test_emby_connection(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        payload = None
    body = payload if isinstance(payload, dict) else {}
    url = str(body.get("url") or "").strip().rstrip("/")
    key = str(body.get("key") or "").strip()
    if not url or not key:
        raise _routes_base.HTTPException(status_code=400, detail="缺少参数: url/key")

    client = await get_http_client()
    users_resp = await client.get(f"{url}/Users", params={"api_key": key}, timeout=12.0)
    if users_resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby 用户接口异常: HTTP {users_resp.status_code}")
    users = users_resp.json() or []
    first_user = users[0] if isinstance(users, list) and users else {}

    info_resp = await client.get(f"{url}/System/Info/Public", params={"api_key": key}, timeout=12.0)
    if info_resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby 信息接口异常: HTTP {info_resp.status_code}")
    info = info_resp.json() or {}

    return {
        "uid": first_user.get("Id") or "",
        "user": first_user.get("Name") or user,
        "server": {
            "server_name": info.get("ServerName") or "",
            "version": info.get("Version") or "",
            "id": info.get("Id") or "",
        },
    }


@router.get("/admin/api/config/test/cloud115", response_class=JSONResponse)
async def config_test_cloud115(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.test_cookie()


@router.get("/admin/api/config/test/mediahelp", response_class=JSONResponse)
async def config_test_mediahelp(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await mediahelp_uc.test()
