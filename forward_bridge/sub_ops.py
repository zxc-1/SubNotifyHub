"""Forward-Bridge: subscription operations.

Higher level operations that update MediaHelp subscriptions and keep SUB_CACHE in
sync.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.metrics import metrics
from settings.timeouts import TimeoutCategory, get_timeout

from .config import log
from .http_client import mh_request_json
from .mh_api import _url_subscription_base
from .notifications import notify_mediahelp
from .seasons import parse_selected_seasons
from .sub_cache import SUB_CACHE, refresh_sub_cache


async def _notify_mediahelp_best_effort(event: str, payload: Dict[str, Any], *, action: str) -> None:
    try:
        await notify_mediahelp(event, payload)
    except Exception as e:
        log(f"⚠️ {action}失败（已忽略）：{type(e).__name__}")


def _parse_tmdb_id(tmdb_id: Any) -> int | None:
    if isinstance(tmdb_id, bool):
        return None
    if isinstance(tmdb_id, int):
        return tmdb_id if tmdb_id > 0 else None
    if isinstance(tmdb_id, float):
        parsed = int(tmdb_id) if tmdb_id.is_integer() else None
        return parsed if parsed and parsed > 0 else None
    try:
        parsed = int(tmdb_id)
        return parsed if parsed > 0 else None
    except (ValueError, TypeError):
        return None


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _normalize_selected_seasons(value: Any) -> List[int]:
    _, seasons = parse_selected_seasons(value)
    return seasons


def _selected_seasons_source(entry: Dict[str, Any], params: Dict[str, Any]) -> Any:
    if "selected_seasons" in entry:
        return entry.get("selected_seasons")
    return params.get("selected_seasons")


async def mh_update_subscription_seasons(
    tmdb_id: int,
    new_seasons: List[int],
    ctx_notify: Optional[Dict[str, Any]] = None,
) -> tuple[bool, str]:
    """Update selected_seasons for a subscription identified by tmdb_id.

    Uses PUT /api/v1/subscription/{uuid}.
    """
    ctx_fields = _as_dict(ctx_notify)
    tmdb_int = _parse_tmdb_id(tmdb_id)
    if tmdb_int is None:
        msg = f"invalid tmdb_id: {tmdb_id}"
        log(f"❌ {msg}")
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": "", "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, msg

    await refresh_sub_cache()
    entry = _as_dict(SUB_CACHE.get(tmdb_int))
    if not entry:
        msg = f"subscription for tmdb_id={tmdb_id} not found"
        log(f"❌ {msg}")
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": "", "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, msg

    raw = _as_dict(entry.get("raw"))
    params = _as_dict(raw.get("params")).copy()
    selected_seasons = _normalize_selected_seasons(new_seasons)
    params["selected_seasons"] = selected_seasons

    custom_name = _as_str(params.get("custom_name"))
    name = _as_str(raw.get("name")) or _as_str(entry.get("name")) or custom_name
    cron = _as_str(raw.get("cron")) or _as_str(params.get("cron")) or "0 */6 * * *"
    uuid = _as_str(entry.get("uuid")) or _as_str(raw.get("uuid"))
    title_for_notify = name or custom_name

    if not uuid:
        msg = f"subscription uuid missing for tmdb_id={tmdb_id}"
        log(f"❌ {msg}")
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": title_for_notify, "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, msg

    body = {"name": name, "cron": cron, "params": params}
    url = f"{_url_subscription_base()}/{uuid}"

    log(f"✏️ 更新订阅: tmdb_id={tmdb_id}, uuid={uuid}, seasons={selected_seasons}")

    status_code, data, err, text_snip = await mh_request_json(
        "PUT",
        url,
        ctx="subscription/update",
        default={},
        json=body,
        timeout=int(get_timeout(TimeoutCategory.HTTP_LONG)),
    )

    if status_code != 200:
        msg = f"MediaHelp 更新订阅 HTTP 非 200: {status_code}"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": title_for_notify, "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, text_snip or msg

    if err:
        log(f"⚠️ {err}")
        msg = "MediaHelp 更新返回非 JSON"
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": title_for_notify, "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, text_snip or msg

    if not isinstance(data, dict):
        msg = "MediaHelp 更新返回格式异常"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": title_for_notify, "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, text_snip or msg

    if not data:
        msg = "MediaHelp 更新返回非 JSON" if text_snip else "MediaHelp 更新返回空 JSON"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": title_for_notify, "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, text_snip or msg

    code = (data or {}).get("code")
    message = str(((data or {}).get("message") or "")).strip()
    if code not in (None, 0, 200):
        msg = f"MediaHelp 更新订阅失败: code={code}, message={message}"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_update_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_update_failed",
            {**ctx_fields, "tmdb_id": tmdb_id, "title": title_for_notify, "detail": msg},
            action="发送 MediaHelp 更新失败通知",
        )
        return False, text_snip or msg

    # Update local cache entry
    entry["selected_seasons"] = list(selected_seasons)
    raw["params"] = params
    entry["raw"] = raw
    SUB_CACHE[tmdb_int] = entry

    log(f"✅ 更新订阅成功，tmdb_id={tmdb_id}, selected_seasons={selected_seasons}")
    await _notify_mediahelp_best_effort(
        "mediahelp_sub_updated_seasons",
        {
            **ctx_fields,
            "tmdb_id": tmdb_id,
            "title": title_for_notify,
            "selected_seasons": list(selected_seasons),
        },
        action="发送 MediaHelp 更新成功通知",
    )

    metrics.inc("forwardbridge_sub_update")
    return True, text_snip


async def mh_delete_subscription(
    tmdb_id: int,
    ctx_notify: Optional[Dict[str, Any]] = None,
    trigger_season: Optional[int] = None,
) -> tuple[bool, str]:
    """Delete MediaHelp subscription by tmdb_id (lookup uuid via SUB_CACHE)."""
    ctx_fields = _as_dict(ctx_notify)
    tmdb_int = _parse_tmdb_id(tmdb_id)
    if tmdb_int is None:
        msg = f"invalid tmdb_id: {tmdb_id}"
        log(f"❌ {msg}")
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": "",
                "media_type": "",
                "season": trigger_season,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, msg

    await refresh_sub_cache()
    entry = _as_dict(SUB_CACHE.get(tmdb_int))
    if not entry:
        msg = f"subscription for tmdb_id={tmdb_id} not found"
        log(f"❌ {msg}")
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": "",
                "media_type": "",
                "season": trigger_season,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, msg

    raw = _as_dict(entry.get("raw"))
    uuid = _as_str(entry.get("uuid")) or _as_str(raw.get("uuid"))
    params = _as_dict(raw.get("params"))
    title_for_notify = _as_str(raw.get("name")) or _as_str(entry.get("name")) or _as_str(params.get("custom_name"))
    media_type = _as_str(params.get("media_type")).lower()
    selected_seasons = _normalize_selected_seasons(_selected_seasons_source(entry, params))

    if not uuid:
        msg = f"subscription uuid missing for tmdb_id={tmdb_id}"
        log(f"❌ {msg}")
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": title_for_notify,
                "media_type": media_type,
                "season": trigger_season,
                "selected_seasons": selected_seasons,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, msg

    url = f"{_url_subscription_base()}/{uuid}"
    log(f"🗑️ 删除订阅: tmdb_id={tmdb_id}, uuid={uuid}")

    status_code, data, err, text_snip = await mh_request_json(
        "DELETE",
        url,
        ctx="subscription/delete",
        default={},
        timeout=int(get_timeout(TimeoutCategory.HTTP_LONG)),
    )

    if status_code != 200:
        msg = f"MediaHelp 删除订阅 HTTP 非 200: {status_code}"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": title_for_notify,
                "media_type": media_type,
                "season": trigger_season,
                "selected_seasons": selected_seasons,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, text_snip or msg

    if err:
        log(f"⚠️ {err}")
        msg = "MediaHelp 删除返回非 JSON"
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": title_for_notify,
                "media_type": media_type,
                "season": trigger_season,
                "selected_seasons": selected_seasons,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, text_snip or msg

    if not isinstance(data, dict):
        msg = "MediaHelp 删除返回格式异常"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": title_for_notify,
                "media_type": media_type,
                "season": trigger_season,
                "selected_seasons": selected_seasons,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, text_snip or msg

    if not data:
        msg = "MediaHelp 删除返回非 JSON" if text_snip else "MediaHelp 删除返回空 JSON"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": title_for_notify,
                "media_type": media_type,
                "season": trigger_season,
                "selected_seasons": selected_seasons,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, text_snip or msg

    code = (data or {}).get("code")
    message = str(((data or {}).get("message") or "")).strip()
    if code not in (None, 0, 200):
        msg = f"MediaHelp 删除订阅失败: code={code}, message={message}"
        log("❌ " + msg)
        metrics.inc("forwardbridge_sub_delete_failed")
        await _notify_mediahelp_best_effort(
            "mediahelp_sub_delete_failed",
            {
                **ctx_fields,
                "tmdb_id": tmdb_id,
                "title": title_for_notify,
                "media_type": media_type,
                "season": trigger_season,
                "selected_seasons": selected_seasons,
                "detail": msg,
            },
            action="发送 MediaHelp 删除失败通知",
        )
        return False, text_snip

    SUB_CACHE.pop(tmdb_int, None)
    log(f"✅ 删除订阅成功，tmdb_id={tmdb_id}")
    await _notify_mediahelp_best_effort(
        "mediahelp_sub_deleted",
        {
            **ctx_fields,
            "tmdb_id": tmdb_id,
            "title": title_for_notify,
            "media_type": media_type,
            "season": trigger_season,
            "selected_seasons": selected_seasons,
        },
        action="发送 MediaHelp 删除成功通知",
    )

    metrics.inc("forwardbridge_sub_delete")
    return True, text_snip


__all__ = ["mh_update_subscription_seasons", "mh_delete_subscription"]
