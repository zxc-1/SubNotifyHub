from __future__ import annotations

import asyncio
from importlib import import_module
from typing import Any, Dict, Optional
from uuid import uuid4

from application.usecases.subscription_entrypoints import get_native_subscription_backend, library_actor, native_selected, subscription_payload
from core.logging import get_biz_logger
from domain.media_workflows.errors import MediaWorkflowError
from forward_bridge.errors import MediaHelpSubscriptionListUnavailable
from forward_bridge.http_client import have_token
from forward_bridge.sub_cache import get_sub_entry, invalidate_sub_entry
from forward_bridge.subscriptions import (
    SUB_CACHE as SUB_CACHE,
)
from forward_bridge.subscriptions import (
    build_subscribe_payload,
    create_mediahelp_sub_task,
    refresh_sub_cache,
)
from integrations.share115 import Share115Client, resolve_best_video_for_share
from integrations.tmdb_match import fetch_tmdb_detail
from ports.settings_provider import get_settings
from tg_bot.common.outmsg import TgOutMessage
from tg_bot.features.share.share_format import _extract_share_fragment_hint, _render_share_receipt
from tg_bot.features.share.share_mh import _mh_update_subscription_and_add_link
from tg_bot.features.share.share_parse import canonicalize_share_link, parse_share_link

biz = get_biz_logger(__name__)


def _share_map_module():
    return import_module("tg_bot.storage.tables.share_map")


def upsert_mapping(*args, **kwargs):
    return _share_map_module().upsert_mapping(*args, **kwargs)


def _picked_payload(picked: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return picked if isinstance(picked, dict) else None


async def _best_effort_fetch_share_title(share_code: Optional[str], receive_code: Optional[str], share_url: str, share_title_hint: Optional[str]) -> str:
    share_title = str(share_title_hint or "").strip()
    if not share_title:
        share_title = _extract_share_fragment_hint(share_url)
    if share_title or not share_code:
        return share_title

    try:
        cookie = str(getattr(get_settings(), "CLOUD115_COOKIE", "") or "").strip()
    except Exception:
        biz.detail(
            "ℹ️ 获取 115 Cookie 失败：无法从配置中读取 CLOUD115_COOKIE。可能原因：配置未设置或格式异常。影响：无法自动获取分享标题，将使用链接中的信息",
            exc_info=True,
        )
        cookie = ""
    if not cookie:
        return share_title

    try:
        async with Share115Client(cookie=cookie) as client:
            best = await resolve_best_video_for_share(client, share_code=share_code, receive_code=receive_code)
        share_title2 = str(best.get("share_title") or "").strip() if isinstance(best, dict) else ""
        return share_title2 or share_title
    except Exception:
        biz.detail(
            "ℹ️ 获取分享标题失败：无法通过 115 API 获取分享链接的标题。可能原因：Cookie 过期、网络问题或分享链接已失效。影响：将使用链接中的信息作为标题",
            exc_info=True,
        )
        return share_title


async def _infer_media_type(tmdb_id: int, media_type: Optional[str]) -> tuple[str, str]:
    normalized = (media_type or "").strip().lower()
    if normalized in ("movie", "tv"):
        return normalized, ""
    try:
        detail = await fetch_tmdb_detail(int(tmdb_id))
        media_type0 = str((detail or {}).get("media_type") or "").strip().lower() if isinstance(detail, dict) else ""
        if media_type0 in ("movie", "tv"):
            return "", media_type0
    except Exception:
        biz.detail(
            "ℹ️ 获取 TMDB 详情失败：无法从 TMDB 获取媒体类型信息。"
            "可能原因：TMDB API 不可用、网络问题或 TMDB ID 无效。"
            "影响：将使用默认媒体类型，可能导致订阅类型不准确",
            exc_info=True,
        )
    return "", ""


async def _persist_share_mapping_safe(
    *,
    share_code: Optional[str],
    receive_code: Optional[str],
    tmdb_id: int,
    media_type: str,
    title: str,
    year: Optional[int],
    season: Optional[int],
    file_sig: Optional[str],
) -> None:
    if not share_code:
        return
    try:
        await asyncio.to_thread(
            upsert_mapping,
            share_code=share_code,
            receive_code=receive_code,
            tmdb_id=int(tmdb_id),
            media_type=media_type,
            title=title,
            year=year,
            season=int(season) if season is not None else None,
            file_sig=(str(file_sig) if file_sig is not None else None),
        )
    except Exception:
        biz.detail(
            "ℹ️ 更新映射失败：无法将分享码与 TMDB ID 的映射关系写入数据库。可能原因：数据库锁定或磁盘 I/O 错误。影响：下次使用相同分享链接时可能需要重新绑定",
            exc_info=True,
        )


# 订阅状态没确认下来的几类原因（订阅列表没读全、上次的改动还在核对、别的操作正占着这个订阅）：
# 原因是给日志看的英文，回给用户的是一句能照着做的话；重发分享链接时会重新核对，链接不会重复加
_STATE_UNCONFIRMED_PREFIXES = ("state_unavailable", "lock_unavailable")
_STATE_UNCONFIRMED_TEXT = "MediaHelp 订阅状态这次没确认下来（订阅列表没读全，或上次的改动还在核对），稍后重发这个分享链接即可补上"


def _readable_detail(detail: object) -> str:
    text = str(detail or "")
    if not text.startswith(_STATE_UNCONFIRMED_PREFIXES):
        return text
    biz.warn(
        "⚠️ 分享链接这次没改成订阅：MediaHelp 订阅状态没确认下来，已提示用户稍后重发。建议：频繁出现时检查 MediaHelp 是否可用。",
        原因=text[:300],
    )
    return _STATE_UNCONFIRMED_TEXT


def _build_subscription_action_line(detail: str) -> str:
    detail_s = str(detail or "")
    no_change = detail_s.startswith("ok_no_change")
    detail_line = "📌 订阅已存在，自选链接已收录（无需更新）" if no_change else "✅ 已更新订阅并加入自选链接"
    if "but_execute" not in detail_s:
        return detail_line
    reason = ""
    try:
        reason = detail_s.split(":", 1)[1].strip() if ":" in detail_s else ""
    except Exception:
        biz.detail(
            "ℹ️ 解析执行失败原因失败：无法从详情字符串中提取失败原因。可能原因：详情格式不符合预期。影响：将显示通用的失败提示",
            exc_info=True,
        )
    return f"{detail_line}（但立即执行失败：{reason[:80]}）" if reason else f"{detail_line}（但立即执行失败）"


async def _build_payload_bundle(
    *,
    tmdb_id: int,
    season: Optional[int],
    mt: str,
    inferred_mt: str,
    picked: Optional[Dict[str, Any]],
    share_title: str,
    share_url: str,
):
    picked2 = _picked_payload(picked)
    payload_type = "tv" if (season is not None or mt == "tv" or inferred_mt == "tv") else "movie"
    sub_title = str((picked2 or {}).get("title") or "").strip() or None
    sub_year = (picked2 or {}).get("year")
    sub_mt = str((picked2 or {}).get("media_type") or mt or inferred_mt or payload_type or "").strip().lower() or None
    payload = await build_subscribe_payload(
        tmdbid=tmdb_id,
        name=sub_title,
        type=(sub_mt or payload_type),
        year=sub_year,
        season=season,
        source_tag="🔗 分享链接",
        source_label="来源",
        source_value=(str(share_title or "").strip() or str(share_url or "").strip()),
    )
    effective_type = str(payload.type or (sub_mt or payload_type or "movie")).strip().lower() or "movie"
    return picked2, sub_title, sub_year, effective_type, payload


async def _build_receipt_text(
    *,
    note: str,
    share_url: str,
    share_code: Optional[str],
    receive_code: Optional[str],
    share_title: str,
    tmdb_id: int,
    season: Optional[int],
    media_type: str,
    sub_title: Optional[str],
    sub_year: Optional[int],
    auto_matched: bool,
    picked: Optional[Dict[str, Any]],
) -> str:
    return _render_share_receipt(
        action_line=note,
        share_url=share_url,
        share_code=str(share_code or ""),
        receive_code=str(receive_code or ""),
        share_title=str(share_title or ""),
        tmdb_id=int(tmdb_id),
        season=(int(season) if season is not None else None),
        media_type=media_type,
        sub_title=str(sub_title or ""),
        sub_year=sub_year,
        auto_matched=bool(auto_matched),
        auto_picked=_picked_payload(picked),
    )


async def _ensure_existing_subscription_task(
    *,
    tmdb_id: int,
    exists: Dict[str, Any],
    season: Optional[int],
    mt: str,
    inferred_mt: str,
    picked: Optional[Dict[str, Any]],
    share_title: str,
    share_url: str,
) -> None:
    try:
        picked2 = _picked_payload(picked)
        sub_title_fw = str((picked2 or {}).get("title") or "").strip() or str((exists.get("raw") or {}).get("name") or "").strip() or None
        sub_year_fw = (picked2 or {}).get("year")
        sub_mt_fw = str((picked2 or {}).get("media_type") or mt or (exists.get("raw") or {}).get("media_type") or inferred_mt or "").strip().lower()
        if sub_mt_fw not in ("movie", "tv"):
            sub_mt_fw = str((exists.get("raw") or {}).get("media_type") or "").strip().lower()
        payload_fw = await build_subscribe_payload(
            tmdbid=tmdb_id,
            name=sub_title_fw,
            type=(sub_mt_fw or "movie"),
            year=sub_year_fw,
            season=season,
            source_tag="🔗 分享链接",
            source_label="来源",
            source_value=(str(share_title or "").strip() or str(share_url or "").strip()),
        )
        ok_create, detail_create = await create_mediahelp_sub_task(payload_fw)
        if not ok_create:
            biz.detail(
                "⚠️ 确保订阅存在未完成：Forward 逻辑返回失败。影响：将继续尝试更新订阅，但订阅创建/补季可能未成功。",
                detail=str(detail_create or "")[:300],
            )
    except Exception:
        biz.detail(
            "ℹ️ 确保订阅存在失败：无法通过 Forward 逻辑确认或更新订阅。"
            "可能原因：MediaHelp API 不可用或网络问题。"
            "影响：将继续尝试更新订阅，但可能缺少部分日志和通知",
            exc_info=True,
        )


async def _resolve_existing_receipt_fields(
    tmdb_id: int,
    *,
    mt: str,
    exists: Dict[str, Any],
    picked: Optional[Dict[str, Any]],
) -> tuple[str, Optional[int], str]:
    picked2 = _picked_payload(picked)
    sub_title = str((picked2 or {}).get("title") or "").strip()
    sub_year = (picked2 or {}).get("year")
    sub_mt = str((picked2 or {}).get("media_type") or (mt or (exists.get("raw") or {}).get("media_type") or "") or "").strip().lower()
    if not sub_title:
        try:
            detail = await fetch_tmdb_detail(int(tmdb_id), prefer_media_type=(sub_mt or None))
        except Exception:
            biz.detail(
                "ℹ️ 获取 TMDB 详情失败：无法从 TMDB 获取订阅标题和年份信息。"
                "可能原因：TMDB API 不可用、网络问题或 TMDB ID 无效。"
                "影响：将使用订阅中已有的标题信息",
                exc_info=True,
            )
            detail = None
        if detail:
            sub_title = str(detail.get("title") or "").strip()
            sub_year = detail.get("year")
            sub_mt = str(detail.get("media_type") or sub_mt or "").strip().lower()
    if not sub_title:
        sub_title = str((exists.get("raw") or {}).get("name") or "").strip()
    return sub_title, sub_year, (sub_mt or "movie")


async def _recreate_deleted_subscription(
    *,
    tmdb_id: int,
    share_url: str,
    share_code: Optional[str],
    receive_code: Optional[str],
    share_title: str,
    season: Optional[int],
    mt: str,
    inferred_mt: str,
    picked: Optional[Dict[str, Any]],
    auto_matched: bool,
) -> Optional[TgOutMessage]:
    try:
        invalidate_sub_entry(int(tmdb_id), mt)
    except Exception:
        biz.detail(
            "ℹ️ 清除缓存失败：无法从本地缓存中移除过期的订阅条目。可能原因：缓存操作异常。影响：可能导致重复的 404 错误，但不影响重建流程",
            exc_info=True,
        )
    try:
        await refresh_sub_cache(force=True)
    except Exception:
        biz.detail(
            "ℹ️ 刷新订阅缓存失败：无法从 MediaHelp 重新获取订阅列表。可能原因：MediaHelp API 不可用或网络问题。影响：将使用可能过期的缓存数据",
            exc_info=True,
        )

    picked2, sub_title, sub_year, effective_type, payload = await _build_payload_bundle(
        tmdb_id=tmdb_id,
        season=season,
        mt=mt,
        inferred_mt=inferred_mt,
        picked=picked,
        share_title=share_title,
        share_url=share_url,
    )
    ok_create, _detail_create = await create_mediahelp_sub_task(payload)
    if not ok_create:
        return None
    ok_update, detail_update = await _mh_update_subscription_and_add_link(
        int(tmdb_id),
        share_url,
        season=season,
        media_type=effective_type,
    )
    if not ok_update:
        # 订阅已经重新提交了，不能再落回「已存在订阅但更新失败」，用户会以为什么都没发生
        return TgOutMessage.plain(f"⚠️ 订阅在 MediaHelp 端已被删除，已重新提交订阅，但加入自选链接失败：{_readable_detail(detail_update)}")
    receipt = await _build_receipt_text(
        note="♻️ 订阅在 MediaHelp 端已被删除，已自动重建并加入自选链接",
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        share_title=share_title,
        tmdb_id=tmdb_id,
        season=season,
        media_type=effective_type,
        sub_title=sub_title,
        sub_year=sub_year,
        auto_matched=auto_matched,
        picked=picked2,
    )
    return TgOutMessage.plain(receipt)


async def _handle_existing_subscription(
    *,
    tmdb_id: int,
    share_url: str,
    share_code: Optional[str],
    receive_code: Optional[str],
    share_title: str,
    season: Optional[int],
    mt: str,
    inferred_mt: str,
    picked: Optional[Dict[str, Any]],
    file_sig: Optional[str],
    auto_matched: bool,
    exists: Dict[str, Any],
) -> TgOutMessage:
    await _ensure_existing_subscription_task(
        tmdb_id=int(tmdb_id),
        exists=exists,
        season=season,
        mt=mt,
        inferred_mt=inferred_mt,
        picked=picked,
        share_title=share_title,
        share_url=share_url,
    )

    ok, detail = await _mh_update_subscription_and_add_link(
        int(tmdb_id),
        share_url,
        season=season,
        media_type=(mt or (exists.get("raw") or {}).get("media_type")),
        entry=exists,
    )
    if ok:
        picked_year = (_picked_payload(picked) or {}).get("year")
        year_value = int(str(picked_year).strip()) if str(picked_year or "").strip().isdigit() else None
        await _persist_share_mapping_safe(
            share_code=share_code,
            receive_code=receive_code,
            tmdb_id=int(tmdb_id),
            media_type=(mt or (exists.get("raw") or {}).get("media_type") or "movie"),
            title=str((exists.get("raw") or {}).get("name") or ""),
            year=year_value,
            season=season,
            file_sig=file_sig,
        )
        sub_title, sub_year, sub_mt = await _resolve_existing_receipt_fields(
            int(tmdb_id),
            mt=mt,
            exists=exists,
            picked=picked,
        )
        receipt = await _build_receipt_text(
            note=_build_subscription_action_line(str(detail or "")),
            share_url=share_url,
            share_code=share_code,
            receive_code=receive_code,
            share_title=share_title,
            tmdb_id=int(tmdb_id),
            season=season,
            media_type=(sub_mt or "movie"),
            sub_title=sub_title,
            sub_year=sub_year,
            auto_matched=auto_matched,
            picked=picked,
        )
        return TgOutMessage.plain(receipt)

    detail_s = str(detail or "")
    if detail_s in {"http_404", "http_410", "subscription_not_found"}:
        recreated = await _recreate_deleted_subscription(
            tmdb_id=int(tmdb_id),
            share_url=share_url,
            share_code=share_code,
            receive_code=receive_code,
            share_title=share_title,
            season=season,
            mt=mt,
            inferred_mt=inferred_mt,
            picked=picked,
            auto_matched=auto_matched,
        )
        if recreated is not None:
            return recreated
    return TgOutMessage.plain(f"❌ 已存在订阅但更新订阅加入链接失败：{_readable_detail(detail)}")


async def _handle_new_subscription(
    *,
    tmdb_id: int,
    share_url: str,
    share_code: Optional[str],
    receive_code: Optional[str],
    share_title: str,
    season: Optional[int],
    mt: str,
    inferred_mt: str,
    picked: Optional[Dict[str, Any]],
    file_sig: Optional[str],
    auto_matched: bool,
) -> TgOutMessage:
    picked2, sub_title, sub_year, effective_type, payload = await _build_payload_bundle(
        tmdb_id=int(tmdb_id),
        season=season,
        mt=mt,
        inferred_mt=inferred_mt,
        picked=picked,
        share_title=share_title,
        share_url=share_url,
    )
    ok_create, detail_create = await create_mediahelp_sub_task(payload)
    if not ok_create:
        return TgOutMessage.plain(f"❌ 创建订阅失败：{_readable_detail(detail_create)[:160]}")

    ok_update, detail_update = await _mh_update_subscription_and_add_link(
        int(tmdb_id),
        share_url,
        season=season,
        media_type=effective_type,
    )
    if not ok_update:
        return TgOutMessage.plain(f"⚠️ 订阅已创建，但更新订阅加入链接失败：{_readable_detail(detail_update)}")

    year_int = None
    try:
        year_int = int(str(payload.year).strip()) if payload.year is not None and str(payload.year).strip().isdigit() else None
    except Exception:
        biz.detail(
            "ℹ️ 解析年份失败：无法将年份值转换为整数。可能原因：年份格式不正确或包含非数字字符。影响：映射记录中将不包含年份信息",
            exc_info=True,
        )
    await _persist_share_mapping_safe(
        share_code=share_code,
        receive_code=receive_code,
        tmdb_id=int(tmdb_id),
        media_type=effective_type,
        title=str(payload.name or ""),
        year=year_int,
        season=season,
        file_sig=file_sig,
    )
    receipt = await _build_receipt_text(
        note=("✅ 已创建订阅并加入自选链接" + ("（但立即执行失败）" if "but_execute" in str(detail_update or "") else "")),
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        share_title=share_title,
        tmdb_id=int(tmdb_id),
        season=season,
        media_type=effective_type,
        sub_title=sub_title,
        sub_year=sub_year,
        auto_matched=auto_matched,
        picked=picked2,
    )
    return TgOutMessage.plain(receipt)


async def _save_native_share(actor_id, tmdb_id, url, season, media_type, picked, title_hint):
    share_code, password = parse_share_link(url)
    if not share_code:
        return TgOutMessage.plain("❌ 无效 115 分享链接")
    backend = get_native_subscription_backend()
    actor = library_actor("tg", str(actor_id))
    details = picked if isinstance(picked, dict) else {}
    media_hint = media_type or details.get("media_type") or ("tv" if season is not None else None)
    explicit_type, inferred_type = await _infer_media_type(int(tmdb_id), media_hint)
    selected_type = explicit_type or inferred_type
    if not selected_type:
        return TgOutMessage.plain("⚠️ 无法确认 TMDB 媒体类型，请选择匹配的电影或剧集后重新保存。")
    title = str(details.get("title") or title_hint or f"TMDB:{tmdb_id}")
    intent = subscription_payload(int(tmdb_id), title, selected_type, season, run_immediately=False)
    intent["lifecycle"] = "paused"
    receipt = await backend.ensure(actor, intent, uuid4().hex)
    item = receipt["subscription"]
    saved = await backend.add_source(actor, item["subscription_id"], item["revision"], canonicalize_share_link(url), password, uuid4().hex)
    command = f"/run {'t' if selected_type == 'tv' else 'm'}{tmdb_id}"
    next_step = f"可用 {command} 执行。"
    if exclusion := saved.get("run_exclusion"):
        reason = {
            "MANUAL_SOURCE_DISABLED": "该自选来源已停用",
            "SOURCE_REMOVED": "全局搜索来源未配置自选来源",
            "SOURCE_DISABLED": "全局搜索来源已停用自选来源",
            "SOURCE_EXCLUDED_BY_POLICY": "当前订阅的搜索来源不包含自选来源",
            "SOURCE_PROVIDER_UNAVAILABLE": "当前订阅策略禁用了该网盘来源",
        }.get(exclusion, f"自选来源暂不可用（{exclusion}）")
        next_step = f"{reason}，此链接当前不会参与订阅搜索。"
    elif item["lifecycle"] == "paused":
        next_step = f"订阅已暂停，请先在订阅管理中恢复，再用 {command} 执行。"
    return TgOutMessage.plain(f"✅ 已保存 115 分享来源\n- 订阅：{title}\n- 本次未提交运行。{next_step}")


async def handle_share_link(
    chat_id: int,
    tmdb_id: int,
    share_url: str,
    *,
    user_id: int | None = None,
    season: Optional[int] = None,
    media_type: Optional[str] = None,
    file_sig: Optional[str] = None,
    # Optional UI context (for "receipt card" rendering)
    picked: Optional[Dict[str, Any]] = None,
    share_title_hint: Optional[str] = None,
    auto_matched: bool = False,
) -> TgOutMessage:
    """Create/update MediaHelp subscription for a 115 share link (v1.7.19 behavior)."""
    s = get_settings()
    if native_selected(s):
        try:
            return await _save_native_share(user_id or chat_id, tmdb_id, str(share_url or "").strip(), season, media_type, picked, share_title_hint)
        except MediaWorkflowError as exc:
            return TgOutMessage.plain(f"⚠️ 分享来源保存未完成：{exc.code}")
    if not s.MEDIAHELP_BASE:
        return TgOutMessage.plain("❌ 未配置 MEDIAHELP_BASE，无法访问 MediaHelp。")

    # MediaHelp auth: either forward runtime token or UI-saved MEDIAHELP_TOKEN
    if not have_token() and not str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip():
        return TgOutMessage.plain(
            "⚠️ MediaHelp 未登录，无法创建/更新订阅。\n"
            "- 方案 A：在【TG Bot】里先登录 MediaHelp（保存 token）\n"
            "- 方案 B：开启【Forward 联动】并在 Forward 里测试登录（会写入 token）"
        )

    share_url = (share_url or "").strip()
    if not share_url:
        return TgOutMessage.plain("❌ 分享链接为空")

    # Cache mapping for future: we only persist after success.
    share_code, receive_code = parse_share_link(share_url)
    # Validate: explicit /bind flow may pass arbitrary URLs.
    # Only real 115 share links have a share_code (/s/<code>).
    if (not share_code) and (not str(share_url).startswith(("quick_sub:", "mh:"))):
        return TgOutMessage.plain("❌ 无效 115 分享链接（无法解析分享码 /s/<code>）")
    # Normalize to a canonical URL to avoid downstream failures caused by
    # polluted/embedded inputs (e.g. .../s/<code>&rhash=... or 115cdn variants).
    share_url = canonicalize_share_link(share_url)

    share_title = await _best_effort_fetch_share_title(share_code, receive_code, share_url, share_title_hint)
    mt, inferred_mt = await _infer_media_type(int(tmdb_id), media_type)

    exists = get_sub_entry(int(tmdb_id), mt)
    if not exists:
        try:
            await refresh_sub_cache(force=True)
        except MediaHelpSubscriptionListUnavailable:
            # 确认不了订阅过没有就不往下走：按「没订阅」去建，已有订阅的会多出一个重复订阅
            biz.detail("ℹ️ 分享链接暂不处理：MediaHelp 订阅列表没读全，判断不了这个条目订阅过没有。", tmdb_id=int(tmdb_id))
            return TgOutMessage.plain("❌ MediaHelp 订阅列表这次没读全，判断不了订阅过没有；为免重复，没有新建订阅。请稍后重发这个分享链接。")
        exists = get_sub_entry(int(tmdb_id), mt)
    if exists:
        return await _handle_existing_subscription(
            tmdb_id=int(tmdb_id),
            share_url=share_url,
            share_code=share_code,
            receive_code=receive_code,
            share_title=share_title,
            season=season,
            mt=mt,
            inferred_mt=inferred_mt,
            picked=picked,
            file_sig=file_sig,
            auto_matched=auto_matched,
            exists=exists,
        )

    return await _handle_new_subscription(
        tmdb_id=int(tmdb_id),
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        share_title=share_title,
        season=season,
        mt=mt,
        inferred_mt=inferred_mt,
        picked=picked,
        file_sig=file_sig,
        auto_matched=auto_matched,
    )
