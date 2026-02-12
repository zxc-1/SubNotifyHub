from __future__ import annotations

import asyncio
import logging
from core.logging import get_biz_logger
from typing import Any, Dict, Optional

from ports.settings_provider import get_settings
from forward_bridge.http_client import have_token
from forward_bridge.subscriptions import (
    SUB_CACHE,
    build_subscribe_payload,
    create_mediahelp_sub_task,
    refresh_sub_cache,
)
from integrations.share115 import Share115Client, resolve_best_video_for_share

from tg_bot.features.share.share_parse import canonicalize_share_link, parse_share_link

from tg_bot.common.patterns import TMDB_EXPLICIT_RE
from tg_bot.common.outmsg import TgOutMessage

from tg_bot.features.share.share_format import _extract_share_fragment_hint, _render_share_receipt
from tg_bot.features.share.share_signatures import compute_share_file_sig
from tg_bot.features.share.share_mh import _mh_update_subscription_and_add_link

from tg_bot.storage import upsert_mapping, upsert_series_mapping, upsert_title_mapping
from integrations.tmdb_match import fetch_tmdb_detail, make_series_fingerprints, make_title_fingerprint

biz = get_biz_logger(__name__)

async def handle_share_link(
    chat_id: int,
    tmdb_id: int,
    share_url: str,
    *,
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

    # Receipt UI: share title hint
    share_title = str(share_title_hint or "").strip()
    if not share_title:
        share_title = _extract_share_fragment_hint(share_url)
    # If still empty, best-effort fetch share title via 115 cookie (optional).
    if (not share_title) and share_code:
        try:
            cookie = str(getattr(get_settings(), "CLOUD115_COOKIE", "") or "").strip()
        except Exception:
            biz.detail(
                "ℹ️ 获取 115 Cookie 失败：无法从配置中读取 CLOUD115_COOKIE。"
                "可能原因：配置未设置或格式异常。"
                "影响：无法自动获取分享标题，将使用链接中的信息",
                exc_info=True,
            )
            cookie = ""
        if cookie:
            try:
                async with Share115Client(cookie=cookie) as cl:
                    best = await resolve_best_video_for_share(
                        cl,
                        share_code=share_code,
                        receive_code=receive_code,
                    )
                st2 = str(best.get("share_title") or "").strip() if isinstance(best, dict) else ""
                if st2:
                    share_title = st2
            except Exception:
                biz.detail(
                    "ℹ️ 获取分享标题失败：无法通过 115 API 获取分享链接的标题。"
                    "可能原因：Cookie 过期、网络问题或分享链接已失效。"
                    "影响：将使用链接中的信息作为标题",
                    exc_info=True,
                )

    # Normalize media_type for season updates.
    mt = (media_type or "").strip().lower()
    if mt not in ("movie", "tv"):
        mt = ""

    # Root fix: explicit-tmdb branch may not provide media_type (and season may be None),
    # but TMDB id can still be a TV show. If we default to "movie" here, we may create
    # a wrong-type subscription. Do a fast TMDB lookup only when needed.
    inferred_mt: str = ""
    if not mt:
        try:
            d0 = await fetch_tmdb_detail(int(tmdb_id))
            mt0 = str((d0 or {}).get("media_type") or "").strip().lower() if isinstance(d0, dict) else ""
            if mt0 in ("movie", "tv"):
                inferred_mt = mt0
        except Exception:
            biz.detail(
                "ℹ️ 获取 TMDB 详情失败：无法从 TMDB 获取媒体类型信息。"
                "可能原因：TMDB API 不可用、网络问题或 TMDB ID 无效。"
                "影响：将使用默认媒体类型，可能导致订阅类型不准确",
                exc_info=True,
            )
            inferred_mt = ""

    # 1) If exists: update + add link + execute
    exists = SUB_CACHE.get(int(tmdb_id))
    if not exists:
        await refresh_sub_cache(force=True)
        exists = SUB_CACHE.get(int(tmdb_id))
    if exists:
        # Ensure the subscription exists / update seasons via Forward logic.
        # Rationale: share-link updates should have the same logs + TG notifications
        # as Forward订阅更新（用户可感知“已更新/已存在”）。
        try:
            picked2 = picked if isinstance(picked, dict) else None
            sub_title_fw = str((picked2 or {}).get("title") or "").strip() or str((exists.get("raw") or {}).get("name") or "").strip() or None
            sub_year_fw = (picked2 or {}).get("year")
            sub_mt_fw = str((picked2 or {}).get("media_type") or mt or (exists.get("raw") or {}).get("media_type") or inferred_mt or "").strip().lower()
            if sub_mt_fw not in ("movie", "tv"):
                sub_mt_fw = str((exists.get("raw") or {}).get("media_type") or "").strip().lower()
            src_val_fw = str(share_title or "").strip() or str(share_url or "").strip()
            payload_fw = await build_subscribe_payload(
                tmdbid=tmdb_id,
                name=sub_title_fw,
                type=(sub_mt_fw or "movie"),
                year=sub_year_fw,
                season=season,
                source_tag="🔗 分享链接",
                source_label="来源",
                source_value=src_val_fw,
            )
            # S3-A: call create_mediahelp_sub_task even when exists, so it will
            # emit notification/logs (already / season_updated).
            await create_mediahelp_sub_task(payload_fw)
        except Exception:
            biz.detail(
                "ℹ️ 确保订阅存在失败：无法通过 Forward 逻辑确认或更新订阅。"
                "可能原因：MediaHelp API 不可用或网络问题。"
                "影响：将继续尝试更新订阅，但可能缺少部分日志和通知",
                exc_info=True,
            )

        ok, detail = await _mh_update_subscription_and_add_link(
            int(tmdb_id),
            share_url,
            season=season,
            media_type=(mt or (exists.get("raw") or {}).get("media_type")),
            entry=exists,
        )
        if ok:
            try:
                if share_code:
                    await asyncio.to_thread(upsert_mapping, 
                        share_code=share_code,
                        receive_code=receive_code,
                        tmdb_id=int(tmdb_id),
                        media_type=(mt or (exists.get("raw") or {}).get("media_type") or "movie"),
                        title=str((exists.get("raw") or {}).get("name") or ""),
                        year=(int(str((picked or {}).get("year") or "").strip()) if isinstance(picked, dict) and str((picked or {}).get("year") or "").strip().isdigit() else None),
                        season=int(season) if season is not None else None,
                        file_sig=(str(file_sig) if file_sig is not None else None),
                    )
            except Exception:
                biz.detail(
                    "ℹ️ 更新映射失败：无法将分享码与 TMDB ID 的映射关系写入数据库。"
                    "可能原因：数据库锁定或磁盘 I/O 错误。"
                    "影响：下次使用相同分享链接时可能需要重新绑定",
                    exc_info=True,
                )
            detail_s = str(detail or "")
            no_change = detail_s.startswith("ok_no_change")
            detail_line = "📌 订阅已存在，自选链接已收录（无需更新）" if no_change else "✅ 已更新订阅并加入自选链接"
            if "but_execute" in detail_s:
                reason = ""
                try:
                    reason = detail_s.split(":", 1)[1].strip() if ":" in detail_s else ""
                except Exception:
                    biz.detail(
                        "ℹ️ 解析执行失败原因失败：无法从详情字符串中提取失败原因。"
                        "可能原因：详情格式不符合预期。"
                        "影响：将显示通用的失败提示",
                        exc_info=True,
                    )
                    reason = ""
                if reason:
                    detail_line += f"（但立即执行失败：{reason[:80]}）"
                else:
                    detail_line += "（但立即执行失败）"
            note = detail_line

            # Build receipt card
            picked2 = picked if isinstance(picked, dict) else None
            sub_title = str((picked2 or {}).get("title") or "").strip()
            sub_year = (picked2 or {}).get("year")
            sub_mt = str((picked2 or {}).get("media_type") or (mt or (exists.get("raw") or {}).get("media_type") or "") or "").strip().lower()
            if not sub_title:
                # Try TMDB detail (if configured), then fallback to subscription name
                try:
                    d = await fetch_tmdb_detail(int(tmdb_id), prefer_media_type=(sub_mt or None))
                except Exception:
                    biz.detail(
                        "ℹ️ 获取 TMDB 详情失败：无法从 TMDB 获取订阅标题和年份信息。"
                        "可能原因：TMDB API 不可用、网络问题或 TMDB ID 无效。"
                        "影响：将使用订阅中已有的标题信息",
                        exc_info=True,
                    )
                    d = None
                if d:
                    sub_title = str(d.get("title") or "").strip()
                    sub_year = d.get("year")
                    sub_mt = str(d.get("media_type") or sub_mt or "").strip().lower()
            if not sub_title:
                sub_title = str((exists.get("raw") or {}).get("name") or "").strip()

            return TgOutMessage.plain(_render_share_receipt(
                action_line=note,
                share_url=share_url,
                share_code=str(share_code or ""),
                receive_code=str(receive_code or ""),
                share_title=str(share_title or ""),
                tmdb_id=int(tmdb_id),
                season=(int(season) if season is not None else None),
                media_type=(sub_mt or "movie"),
                sub_title=str(sub_title or ""),
                sub_year=(sub_year),
                auto_matched=bool(auto_matched),
                auto_picked=picked2,
            ))

        # Root-fix: if MediaHelp reports 404/410 on PUT, the subscription was likely deleted on the server
        # but we still had a stale uuid in SUB_CACHE. Auto-heal by recreating the subscription and retrying.
        try:
            d0 = str(detail or "")
        except Exception:
            biz.detail(
                "ℹ️ 转换详情字符串失败：无法将详情对象转换为字符串。"
                "可能原因：详情对象类型异常。"
                "影响：无法判断是否需要自动重建订阅",
                exc_info=True,
            )
            d0 = ""
        if d0 in {"http_404", "http_410", "subscription_not_found"}:
            try:
                # Purge local stale cache entry to avoid repeated 404 loops.
                try:
                    SUB_CACHE.pop(int(tmdb_id), None)
                except Exception:
                    biz.detail(
                        "ℹ️ 清除缓存失败：无法从本地缓存中移除过期的订阅条目。"
                        "可能原因：缓存操作异常。"
                        "影响：可能导致重复的 404 错误，但不影响重建流程",
                        exc_info=True,
                    )
                    pass
                await refresh_sub_cache(force=True)
            except Exception:
                biz.detail(
                    "ℹ️ 刷新订阅缓存失败：无法从 MediaHelp 重新获取订阅列表。"
                    "可能原因：MediaHelp API 不可用或网络问题。"
                    "影响：将使用可能过期的缓存数据",
                    exc_info=True,
                )
                pass

            # Recreate + re-append link (same as "not exists" path).
            p_type = "tv" if (season is not None or mt == "tv" or inferred_mt == "tv") else "movie"
            picked2 = picked if isinstance(picked, dict) else None
            sub_title = str((picked2 or {}).get("title") or "").strip() or None
            sub_year = (picked2 or {}).get("year")
            sub_mt = str((picked2 or {}).get("media_type") or mt or inferred_mt or p_type or "").strip().lower() or None
            src_val = str(share_title or "").strip() or str(share_url or "").strip()
            payload = await build_subscribe_payload(
                tmdbid=tmdb_id,
                name=sub_title,
                type=(sub_mt or p_type),
                year=sub_year,
                season=season,
                source_tag="🔗 分享链接",
                source_label="来源",
                source_value=src_val,
            )
            eff_type = str(payload.type or (sub_mt or p_type or "movie")).strip().lower() or "movie"

            ok2, detail2 = await create_mediahelp_sub_task(payload)
            if ok2:
                ok3, detail3 = await _mh_update_subscription_and_add_link(
                    int(tmdb_id),
                    share_url,
                    season=season,
                    media_type=eff_type,
                )
                if ok3:
                    note = "♻️ 订阅在 MediaHelp 端已被删除，已自动重建并加入自选链接"
                    return TgOutMessage.plain(
                        _render_share_receipt(
                            action_line=note,
                            share_url=share_url,
                            share_code=str(share_code or ""),
                            receive_code=str(receive_code or ""),
                            share_title=str(share_title or ""),
                            tmdb_id=int(tmdb_id),
                            season=(int(season) if season is not None else None),
                            media_type=eff_type,
                            sub_title=str(sub_title or ""),
                            sub_year=(sub_year),
                            auto_matched=bool(auto_matched),
                            auto_picked=picked2,
                        )
                    )

        return TgOutMessage.plain(f"❌ 已存在订阅但更新订阅加入链接失败：{detail}")

    # 2) Not exists: create minimal, then append
    p_type = "tv" if (season is not None or mt == "tv" or inferred_mt == "tv") else "movie"

    # Single entry for payload normalization/title resolution.
    picked2 = picked if isinstance(picked, dict) else None
    sub_title = str((picked2 or {}).get("title") or "").strip() or None
    sub_year = (picked2 or {}).get("year")
    sub_mt = str((picked2 or {}).get("media_type") or mt or inferred_mt or p_type or "").strip().lower() or None

    src_val = str(share_title or "").strip() or str(share_url or "").strip()
    payload = await build_subscribe_payload(
        tmdbid=tmdb_id,
        name=sub_title,
        type=(sub_mt or p_type),
        year=sub_year,
        season=season,
        source_tag="🔗 分享链接",
        source_label="来源",
        source_value=src_val,
    )

    eff_type = str(payload.type or (sub_mt or p_type or "movie")).strip().lower() or "movie"

    ok2, detail2 = await create_mediahelp_sub_task(payload)
    if not ok2:
        return TgOutMessage.plain(f"❌ 创建订阅失败：{str(detail2)[:160]}")

    ok3, detail3 = await _mh_update_subscription_and_add_link(
        int(tmdb_id),
        share_url,
        season=season,
        media_type=eff_type,
    )
    if ok3:
        try:
            if share_code:
                # share_tmdb_map.year is INTEGER
                y_int = None
                try:
                    y_int = int(str(payload.year).strip()) if payload.year is not None and str(payload.year).strip().isdigit() else None
                except Exception:
                    biz.detail(
                        "ℹ️ 解析年份失败：无法将年份值转换为整数。"
                        "可能原因：年份格式不正确或包含非数字字符。"
                        "影响：映射记录中将不包含年份信息",
                        exc_info=True,
                    )
                    y_int = None
                await asyncio.to_thread(upsert_mapping, 
                    share_code=share_code,
                    receive_code=receive_code,
                    tmdb_id=int(tmdb_id),
                    media_type=eff_type,
                    title=str(payload.name or ""),
                    year=y_int,
                    season=int(season) if season is not None else None,
                    file_sig=(str(file_sig) if file_sig is not None else None),
                )
        except Exception:
            biz.detail(
                "ℹ️ 更新映射失败：无法将分享码与 TMDB ID 的映射关系写入数据库。"
                "可能原因：数据库锁定或磁盘 I/O 错误。"
                "影响：下次使用相同分享链接时可能需要重新绑定",
                exc_info=True,
            )

        detail_line = "✅ 已创建订阅并加入自选链接"
        detail3_s = str(detail3 or "")
        if "but_execute" in detail3_s:
            detail_line += "（但立即执行失败）"
        note = detail_line

        return TgOutMessage.plain(
            _render_share_receipt(
                action_line=note,
                share_url=share_url,
                share_code=str(share_code or ""),
                receive_code=str(receive_code or ""),
                share_title=str(share_title or ""),
                tmdb_id=int(tmdb_id),
                season=(int(season) if season is not None else None),
                media_type=eff_type,
                sub_title=str(sub_title or ""),
                sub_year=(sub_year),
                auto_matched=bool(auto_matched),
                auto_picked=picked2,
            )
        )

    return TgOutMessage.plain(f"⚠️ 订阅已创建，但更新订阅加入链接失败：{detail3}")


# Export everything (including underscore-prefixed helpers) for split modules
# that rely on `from .share_flow_core import *`.
__all__ = [
    k for k in list(globals().keys()) if not k.startswith("__") and k != "__all__"
]


