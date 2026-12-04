from __future__ import annotations

from typing import Any, Dict, Optional, Tuple
from uuid import uuid4

from application.usecases.subscription_entrypoints import get_native_subscription_backend, iter_subscriptions, library_actor, native_selected
from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from domain.media_workflows.errors import MediaWorkflowError
from forward_bridge.config import log
from forward_bridge.http_client import mh_execute_subscription, mh_request_json
from forward_bridge.notify_ctx import set_notify_ctx
from forward_bridge.sub_cache import confirm_sub_entry, get_sub_entry, invalidate_sub_entry
from forward_bridge.sub_ops import resolve_mutation_type
from forward_bridge.subscription_coordination import subscription_guard
from forward_bridge.subscription_identity import SubscriptionStateUnavailable
from forward_bridge.subscription_receipts import begin_update, clear_state, confirm_subscription
from forward_bridge.subscription_state_repo import SubscriptionStateRepo
from forward_bridge.subscriptions import SUB_CACHE as SUB_CACHE
from forward_bridge.subscriptions import parse_selected_seasons
from forward_bridge.subscriptions import refresh_sub_cache as refresh_sub_cache
from integrations.share115 import parse_share_url
from ports.settings_provider import get_settings
from settings.timeouts import TimeoutCategory, get_timeout

biz = get_biz_logger(__name__)


def _safe_log(message: str) -> None:
    try:
        log(message)
    except Exception:
        biz.detail(
            "ℹ️ 记录日志失败：无法写入 Share 订阅更新相关日志。可能原因：日志系统异常。影响：该操作将不会被记录，但不影响主流程",
            exc_info=True,
        )


def _safe_parse_share_url(url: str) -> tuple[Optional[str], Optional[str]]:
    try:
        return parse_share_url(str(url or ""))
    except Exception:
        return None, None


async def _load_subscription_entry(tmdb_id: int, entry: Optional[Dict[str, Any]], media_type: str = "") -> Optional[Dict[str, Any]]:
    # Caller holds the identity guard; supplied entries may be stale.
    return await SubscriptionStateRepo().refresh_entry(tmdb_id, media_type)


def _canonicalize_existing_link(link: str) -> tuple[str, Optional[str], Optional[str]]:
    clean = str(link or "").strip()
    if not clean:
        return "", None, None
    share_code, receive_code = _safe_parse_share_url(clean)
    if not share_code:
        return clean, None, None
    try:
        from integrations.share115 import build_share_url

        receive_code_s = str(receive_code or "").strip() or None
        canonical = build_share_url(str(share_code), receive_code_s, "115.com") or clean
    except Exception:
        biz.detail(
            "ℹ️ 构建分享链接失败：无法将分享码规范化为标准链接格式。可能原因：分享码格式异常或模块导入失败。影响：将使用原始链接",
            exc_info=True,
        )
        canonical = clean
    return canonical, share_code, receive_code


def _merge_user_custom_links(existing_links: Any, new_link: str) -> tuple[list[str], bool]:
    links0 = existing_links if isinstance(existing_links, list) else []
    merged: list[str] = []
    seen_share_codes: set[str] = set()
    new_share_code, new_receive_code = _safe_parse_share_url(new_link)
    same_share_index: int | None = None
    changed = False

    for item in links0:
        canonical, share_code, _receive_code = _canonicalize_existing_link(str(item or "").strip())
        if not canonical:
            continue
        if share_code:
            if share_code in seen_share_codes:
                changed = True
                continue
            seen_share_codes.add(share_code)
            merged.append(canonical)
            if new_share_code and share_code == new_share_code:
                same_share_index = len(merged) - 1
            continue
        merged.append(canonical)

    if not new_link:
        return merged, changed
    if not new_share_code:
        if str(new_link) not in merged:
            merged.append(str(new_link))
            changed = True
        return merged, changed
    if same_share_index is None:
        merged.append(str(new_link))
        return merged, True

    _existing_share_code, existing_receive_code = _safe_parse_share_url(str(merged[same_share_index] or ""))
    existing_receive_code = str(existing_receive_code or "").strip()
    new_receive_code = str(new_receive_code or "").strip()
    if (str(merged[same_share_index]) != str(new_link)) and (new_receive_code or (not existing_receive_code)):
        merged[same_share_index] = str(new_link)
        changed = True
    return merged, changed


def _merge_selected_seasons(params: Dict[str, Any], raw: Dict[str, Any], *, season: Optional[int], media_type: Optional[str]) -> bool:
    sub_mt = (params.get("media_type") or raw.get("media_type") or media_type or "").strip().lower()
    if season is None or sub_mt != "tv" or not parse_bool_flag(getattr(get_settings(), "ENABLE_SEASON_FILTER", False), default=False):
        return False
    is_all, seasons_int = parse_selected_seasons(params.get("selected_seasons"))
    if is_all or not seasons_int or int(season) in set(int(x) for x in seasons_int):
        return False
    params["selected_seasons"] = sorted(set(seasons_int + [int(season)]))
    return True


async def _put_subscription_update(
    *,
    tmdb_id: int,
    uuid: str,
    body: Dict[str, Any],
) -> tuple[bool, str, Optional[Dict[str, Any]], Optional[str], str]:
    base = str(get_settings().MEDIAHELP_BASE or "").rstrip("/")
    url = f"{base}/api/v1/subscription/{uuid}"
    status_code, data, err, _snip = await mh_request_json(
        "PUT",
        url,
        ctx="tg_bot:subscription/update",
        default={},
        json=body,
        timeout=get_timeout(TimeoutCategory.MH_API, default=30.0),
    )
    if status_code != 200:
        _safe_log(f"❌ Share PUT 失败: status={status_code} tmdb_id={tmdb_id} uuid={uuid}")
        if int(status_code or 0) in (404, 410):
            try:
                invalidate_sub_entry(int(tmdb_id), str((body.get("params") or {}).get("media_type") or ""))
            except Exception:
                biz.detail(
                    "ℹ️ 清除缓存失败：无法从本地缓存中移除已删除的订阅条目。可能原因：缓存操作异常。影响：可能导致后续请求继续使用过期的 uuid",
                    exc_info=True,
                )
            return False, "subscription_not_found", data, err, uuid
        return False, f"http_{status_code}", data, err, uuid
    if err:
        _safe_log(f"❌ Share PUT 返回非 JSON: tmdb_id={tmdb_id} uuid={uuid}")
        return False, "non_json", data, err, uuid
    if not isinstance(data, dict) or not data:
        return False, "state_unavailable: invalid PUT response", data, err, uuid
    code = data.get("code")
    if code not in (None, 0, 200):
        _safe_log(f"❌ Share PUT code 异常: code={code} tmdb_id={tmdb_id} uuid={uuid}")
        return False, f"code_{code}", data, err, uuid
    _safe_log(f"✅ Share PUT 更新成功: tmdb_id={tmdb_id} uuid={uuid}")
    return True, "ok", data, err, uuid


def _patch_subscription_cache(tmdb_id: int, *, links: list[str], params: Dict[str, Any]) -> None:
    try:
        cache_entry = get_sub_entry(int(tmdb_id), str(params.get("media_type") or ""))
        if not isinstance(cache_entry, dict):
            return
        raw_cache = cache_entry.get("raw")
        if not isinstance(raw_cache, dict):
            raw_cache = {}
        params_cache = raw_cache.get("params")
        if not isinstance(params_cache, dict):
            params_cache = {}
        params_cache["user_custom_links"] = links
        if "selected_seasons" in params:
            params_cache["selected_seasons"] = params.get("selected_seasons")
        raw_cache["params"] = params_cache
        cache_entry["raw"] = raw_cache
        if "selected_seasons" in params:
            is_all, seasons = parse_selected_seasons(params.get("selected_seasons"))
            cache_entry["selected_seasons"] = [] if is_all else list(seasons or [])
        kind = str(cache_entry.get("media_type") or params.get("media_type") or "")
        confirm_sub_entry(tmdb_id, kind, cache_entry)
    except Exception:
        biz.detail(
            "ℹ️ 更新缓存失败：无法将最新的订阅参数同步到本地缓存。可能原因：缓存结构异常或并发访问冲突。影响：后续操作可能使用旧的参数值",
            exc_info=True,
        )


async def _execute_subscription(uuid: str, *, changed: bool, tmdb_id: int) -> tuple[bool, str]:
    try:
        ok_exec, detail_exec = await mh_execute_subscription(str(uuid))
        if ok_exec:
            return True, "ok_updated" if changed else "ok_no_change"
        _safe_log(f"⚠️ Share 立即执行失败: tmdb_id={tmdb_id} uuid={uuid} detail={(detail_exec or '')[:120]}")
        prefix = "ok_updated" if changed else "ok_no_change"
        return True, f"{prefix}_but_execute_failed:{(detail_exec or '')[:120]}"
    except Exception as exc:
        biz.detail(
            "ℹ️ 执行订阅失败：在调用 MediaHelp 执行订阅时发生异常。"
            "可能原因：网络问题、MediaHelp API 不可用或订阅配置异常。"
            "影响：订阅已更新但未立即执行，将在下次定时任务时执行",
            exc_info=True,
        )
        _safe_log(f"⚠️ Share 立即执行异常: tmdb_id={tmdb_id} uuid={uuid} err={str(exc)[:120]}")
        prefix = "ok_updated" if changed else "ok_no_change"
        return True, f"{prefix}_but_execute_exception:{str(exc)[:120]}"


async def _update_subscription_and_add_link_locked(
    tmdb_id: int,
    link: str,
    *,
    season: Optional[int] = None,
    media_type: Optional[str] = None,
    entry: Optional[Dict[str, Any]] = None,
    verified_entry: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """Update (PUT) an existing subscription, merge in custom link (+ season), then execute.

    v1.7.19 behavior:
      - refresh list cache (with retry) to get uuid
      - merge params.user_custom_links
      - merge params.selected_seasons when season filter is enabled and subscription is TV
      - PUT /api/v1/subscription/{uuid}
      - POST /api/v1/subscription/{uuid}/execute (best-effort)
    """
    try:
        set_notify_ctx({"source_tag": "分享链接"})
    except Exception:
        biz.detail(
            "ℹ️ 设置通知上下文失败：无法为当前请求设置来源标签。可能原因：上下文管理器异常。影响：系统通知可能无法正确归因到分享链接来源",
            exc_info=True,
        )
    entry = verified_entry if verified_entry is not None else await _load_subscription_entry(int(tmdb_id), entry, str(media_type or ""))
    if not entry:
        return False, "subscription_not_found"

    raw = entry.get("raw") or {}
    if entry.get("receipt_only") or not isinstance(raw.get("params"), dict):
        return False, "state_unavailable: complete remote params required before PUT"
    params = (raw.get("params") or {}).copy()
    uuid = entry.get("uuid") or raw.get("uuid")
    if not uuid:
        return False, "uuid_missing"

    sc_dbg, _rc_dbg = _safe_parse_share_url(str(link or ""))
    _safe_log(f"📩 Share 更新订阅: tmdb_id={tmdb_id} uuid={uuid} sc={sc_dbg or '-'} season={season if season is not None else '-'}")

    links, links_changed = _merge_user_custom_links(params.get("user_custom_links") or [], str(link or ""))
    old_links_count = len(params.get("user_custom_links") or []) if isinstance(params.get("user_custom_links"), list) else 0
    params["user_custom_links"] = links
    seasons_changed = _merge_selected_seasons(params, raw, season=season, media_type=media_type)
    changed = bool(links_changed or seasons_changed)
    _safe_log(f"ℹ️ Share 合并参数: links={old_links_count}->{len(links)} changed={changed}")

    name = raw.get("name") or params.get("custom_name") or entry.get("name") or ""
    cron = raw.get("cron") or params.get("cron") or entry.get("cron") or "0 */6 * * *"

    if changed:
        body = {"name": name, "cron": cron, "params": params}
        _safe_log(f"📩 Share PUT 更新订阅: tmdb_id={tmdb_id} uuid={uuid}")
        kind = str(media_type or entry.get("media_type") or "")
        begin_update(kind, int(tmdb_id), str(uuid), params)
        ok_put, detail, _data, _err, uuid = await _put_subscription_update(tmdb_id=int(tmdb_id), uuid=str(uuid), body=body)
        if not ok_put:
            if detail == "subscription_not_found" or detail in {
                f"{prefix}_{code}" for prefix in ("http", "code") for code in (400, 401, 403, 404, 405, 410, 422)
            }:
                clear_state(kind, int(tmdb_id))
            return False, detail
        _, seasons = parse_selected_seasons(params.get("selected_seasons"))
        confirm_subscription(kind, int(tmdb_id), str(uuid), seasons, params=params)
        if verified_entry is None:
            _patch_subscription_cache(int(tmdb_id), links=links, params=params)
        else:
            confirm_sub_entry(int(tmdb_id), kind, {**entry, "raw": {**raw, "params": params}, "selected_seasons": seasons})

    if not changed:
        _safe_log(f"ℹ️ Share 无需 PUT（无变化）: tmdb_id={tmdb_id} uuid={uuid}")

    return await _execute_subscription(str(uuid), changed=changed, tmdb_id=int(tmdb_id))


async def _mh_update_subscription_and_add_link(
    tmdb_id: int,
    link: str,
    *,
    season: Optional[int] = None,
    media_type: Optional[str] = None,
    entry: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    if native_selected():
        try:
            backend = get_native_subscription_backend()
            actor = library_actor("tg", "subscription-source")
            filters = {"media_type": media_type} if media_type in {"movie", "tv"} else {}
            matches = [row async for row in iter_subscriptions(actor, backend=backend, **filters) if row["tmdb_id"] == tmdb_id]
            if len(matches) != 1:
                return False, "NOT_FOUND" if not matches else "SUBSCRIPTION_AMBIGUOUS"
            item = matches[0]
            await backend.add_source(actor, item["subscription_id"], item["revision"], link, None, uuid4().hex)
            return True, "source_saved"
        except MediaWorkflowError as exc:
            return False, exc.code
    try:
        kind = await resolve_mutation_type(tmdb_id, str(media_type or ""))
        async with subscription_guard(kind, tmdb_id):
            return await _update_subscription_and_add_link_locked(
                tmdb_id,
                link,
                season=season,
                media_type=kind,
                entry=None,
            )
    except (SubscriptionStateUnavailable, OSError, ValueError) as exc:
        return False, str(exc)
