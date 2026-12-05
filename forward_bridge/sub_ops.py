"""Subscription mutations using the same identity guard as creation and sharing."""

from __future__ import annotations

from typing import Any

from core.metrics import metrics
from settings.timeouts import TimeoutCategory, get_timeout

from .config import log
from .http_client import mh_request_json
from .mediahelp_instance import assert_mediahelp_target_current
from .mh_api import _url_subscription_base
from .notifications import notify_mediahelp
from .seasons import parse_selected_seasons
from .sub_cache import SUB_CACHE as SUB_CACHE
from .sub_cache import confirm_sub_entry, remove_sub_uuid
from .sub_cache import refresh_sub_cache as refresh_sub_cache
from .subscription_coordination import subscription_guard
from .subscription_identity import SubscriptionStateUnavailable, entry_media_type, normalize_media_type
from .subscription_mutation import before_subscription_mutation
from .subscription_receipts import begin_update, clear_state, confirm_subscription


async def _notify_mediahelp_best_effort(event: str, payload: dict[str, Any], *, action: str) -> None:
    try:
        await notify_mediahelp(event, payload)
    except Exception as exc:
        log(f"⚠️ {action}失败（已忽略）：{type(exc).__name__}")


def _parse_tmdb_id(tmdb_id: Any) -> int | None:
    if isinstance(tmdb_id, bool):
        return None
    if isinstance(tmdb_id, float) and not tmdb_id.is_integer():
        return None
    try:
        value = int(tmdb_id)
        return value if value > 0 else None
    except (ValueError, TypeError):
        return None


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _as_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _entry_fields(entry: dict) -> tuple[dict, dict, str, str, str]:
    raw = _as_dict(entry.get("raw"))
    params = _as_dict(raw.get("params")).copy()
    name = _as_str(raw.get("name")) or _as_str(entry.get("name")) or _as_str(params.get("custom_name"))
    cron = _as_str(raw.get("cron")) or _as_str(params.get("cron")) or _as_str(entry.get("cron")) or "0 */6 * * *"
    uuid = _as_str(entry.get("uuid")) or _as_str(raw.get("uuid"))
    return raw, params, name, cron, uuid


async def _failed(operation: str, tmdb_id: Any, message: str, ctx: dict, entry: dict | None = None) -> tuple[bool, str]:
    _, params, name, _, _ = _entry_fields(entry or {})
    metrics.inc(f"forwardbridge_sub_{operation}_failed")
    await _notify_mediahelp_best_effort(
        f"mediahelp_sub_{operation}_failed",
        {
            **ctx,
            "tmdb_id": tmdb_id,
            "title": name,
            "detail": message,
            "media_type": entry_media_type(entry or {}),
            "selected_seasons": params.get("selected_seasons") or [],
        },
        action="发送 MediaHelp 失败通知",
    )
    return False, message


def _response_error(operation: str, status: int, data: Any, err: Any, text: str) -> str:
    label = "更新" if operation == "update" else "删除"
    if status != 200:
        return f"MediaHelp {label}订阅 HTTP 非 200: {status}"
    if err:
        return f"MediaHelp {label}返回非 JSON"
    if not isinstance(data, dict):
        return f"MediaHelp {label}返回格式异常"
    if not data:
        return f"MediaHelp {label}返回非 JSON" if text else f"MediaHelp {label}返回空 JSON"
    if data.get("code") not in (None, 0, 200):
        return f"MediaHelp {label}订阅失败: code={data.get('code')}, message={str(data.get('message') or '').strip()}"
    return ""


async def _mutate(method: str, uuid: str, body: dict | None = None) -> tuple[bool, str, str, bool]:
    operation = "update" if method == "PUT" else "delete"
    kwargs = {"json": body} if body is not None else {}
    status, data, err, text = await mh_request_json(
        method,
        f"{_url_subscription_base()}/{uuid}",
        ctx=f"subscription/{operation}",
        default={},
        timeout=int(get_timeout(TimeoutCategory.HTTP_LONG)),
        **kwargs,
    )
    message = _response_error(operation, status, data, err, text)
    rejected_codes = (400, 401, 403, 404, 405, 410, 422)
    definitely_rejected = status in rejected_codes or (status == 200 and isinstance(data, dict) and data.get("code") in rejected_codes)
    return not bool(message), text or message, message, definitely_rejected


async def resolve_mutation_type(tmdb_id: int, media_type: str = "") -> str:
    from .subscription_state_repo import SubscriptionStateRepo

    if media_type:
        kind = normalize_media_type(media_type)
        if not kind:
            raise SubscriptionStateUnavailable("identity_unavailable: invalid media type")
        return kind
    entry = await SubscriptionStateRepo().refresh_entry(tmdb_id)
    if not entry:
        raise SubscriptionStateUnavailable(f"subscription for tmdb_id={tmdb_id} not found; identity_unavailable")
    return entry_media_type(entry)


async def mh_update_subscription_seasons(
    tmdb_id: int,
    new_seasons: list[int],
    ctx_notify: dict | None = None,
    *,
    media_type: str = "",
) -> tuple[bool, str]:
    ctx = _as_dict(ctx_notify)
    number = _parse_tmdb_id(tmdb_id)
    if number is None:
        return await _failed("update", tmdb_id, f"invalid tmdb_id: {tmdb_id}", ctx)
    try:
        kind = await resolve_mutation_type(number, media_type)
        async with subscription_guard(kind, number):
            from .subscription_state_repo import SubscriptionStateRepo

            entry = await SubscriptionStateRepo().refresh_entry(number, kind)
            return await update_seasons_locked(number, new_seasons, media_type=kind, entry=entry, ctx_notify=ctx)
    except (SubscriptionStateUnavailable, OSError, ValueError) as exc:
        return await _failed("update", number, str(exc), ctx)


async def update_seasons_locked(
    tmdb_id: int,
    new_seasons: list[int],
    *,
    media_type: str,
    entry: dict | None,
    ctx_notify: dict | None = None,
    execute_pending: bool = False,
) -> tuple[bool, str]:
    """Caller holds subscription_guard and supplies its fresh, complete entry."""
    ctx = _as_dict(ctx_notify)
    if not entry:
        return await _failed("update", tmdb_id, f"subscription for tmdb_id={tmdb_id} not found", ctx)
    raw, params, name, cron, uuid = _entry_fields(entry)
    if entry_media_type(entry) != media_type:
        return await _failed("update", tmdb_id, "identity_unavailable: type mismatch", ctx, entry)
    if not uuid:
        return await _failed("update", tmdb_id, f"subscription uuid missing for tmdb_id={tmdb_id}", ctx, entry)
    if entry.get("receipt_only") or not isinstance(raw.get("params"), dict):
        return await _failed("update", tmdb_id, "state_unavailable: complete remote params required before PUT", ctx, entry)
    _, seasons = parse_selected_seasons(new_seasons)
    params["selected_seasons"] = seasons
    begin_update(media_type, tmdb_id, uuid, params, execute_pending=execute_pending)
    try:
        before_subscription_mutation("update_seasons", media_type, tmdb_id)
    except Exception:
        clear_state(media_type, tmdb_id)
        raise
    ok, detail, message, definitely_rejected = await _mutate("PUT", uuid, {"name": name, "cron": cron, "params": params})
    assert_mediahelp_target_current()
    if not ok:
        if definitely_rejected:
            clear_state(media_type, tmdb_id)
        await _failed("update", tmdb_id, message, ctx, entry)
        return False, detail
    entry["selected_seasons"] = seasons
    raw["params"] = params
    entry["raw"] = raw
    records = entry.get("subscriptions") or []
    for record in records:
        if record.get("uuid") == uuid:
            record.update(selected_seasons=seasons, raw=raw)
    confirm_sub_entry(tmdb_id, media_type, entry)
    confirm_subscription(media_type, tmdb_id, uuid, seasons, params=params, execute_pending=execute_pending)
    await _notify_mediahelp_best_effort(
        "mediahelp_sub_updated_seasons",
        {**ctx, "tmdb_id": tmdb_id, "title": name, "selected_seasons": seasons},
        action="发送 MediaHelp 更新成功通知",
    )
    metrics.inc("forwardbridge_sub_update")
    return True, detail


async def mh_delete_subscription(
    tmdb_id: int,
    ctx_notify: dict | None = None,
    trigger_season: int | None = None,
    *,
    media_type: str = "",
) -> tuple[bool, str]:
    ctx = {**_as_dict(ctx_notify), "season": trigger_season}
    number = _parse_tmdb_id(tmdb_id)
    if number is None:
        return await _failed("delete", tmdb_id, f"invalid tmdb_id: {tmdb_id}", ctx)
    try:
        kind = await resolve_mutation_type(number, media_type)
        async with subscription_guard(kind, number):
            from .subscription_state_repo import SubscriptionStateRepo

            entry = await SubscriptionStateRepo().refresh_entry(number, kind)
            return await delete_subscription_locked(number, media_type=kind, entry=entry, ctx_notify=ctx)
    except (SubscriptionStateUnavailable, OSError, ValueError) as exc:
        return await _failed("delete", number, str(exc), ctx)


async def delete_subscription_locked(tmdb_id: int, *, media_type: str, entry: dict | None, ctx_notify: dict | None = None) -> tuple[bool, str]:
    ctx = _as_dict(ctx_notify)
    if not entry:
        return await _failed("delete", tmdb_id, f"subscription for tmdb_id={tmdb_id} not found", ctx)
    _, params, name, _, uuid = _entry_fields(entry)
    if entry_media_type(entry) != media_type:
        return await _failed("delete", tmdb_id, "identity_unavailable: type mismatch", ctx, entry)
    if not uuid:
        return await _failed("delete", tmdb_id, f"subscription uuid missing for tmdb_id={tmdb_id}", ctx, entry)
    ok, detail, message, _ = await _mutate("DELETE", uuid)
    assert_mediahelp_target_current()
    if not ok:
        await _failed("delete", tmdb_id, message, ctx, entry)
        return False, detail
    clear_state(media_type, tmdb_id)
    remove_sub_uuid(tmdb_id, media_type, uuid)
    _, seasons = parse_selected_seasons(entry.get("selected_seasons", params.get("selected_seasons")))
    await _notify_mediahelp_best_effort(
        "mediahelp_sub_deleted",
        {**ctx, "tmdb_id": tmdb_id, "title": name, "media_type": media_type, "selected_seasons": seasons},
        action="发送 MediaHelp 删除成功通知",
    )
    metrics.inc("forwardbridge_sub_delete")
    return True, detail


__all__ = ["mh_update_subscription_seasons", "mh_delete_subscription"]
