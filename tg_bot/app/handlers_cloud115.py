from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from ports.tg_bot_api import tg_send_message_ret, tg_edit_message, tg_edit_message_kb
from ..common.outmsg import TgOutMessage
from ..storage import get_lixian_dir_pick_mode

from ..features import cloud115 as c115

biz = get_biz_logger(__name__)


async def run_cloud115_offline_submit(
    *,
    chat_id: int,
    user_id: int,
    urls: List[str],
    wp_path_id_override: Optional[int],
    edit_message_id: Optional[int] = None,
) -> None:
    """Submit offline urls to 115, preserving v14 behavior (dir pick / edit processing)."""
    urls = list(urls or [])
    if not urls:
        return

    if wp_path_id_override:
        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
            except Exception:
                biz.detail("⚠️ 编辑离线任务消息失败", exc_info=True)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
            mid = int(processing or 0)

        try:
            try:
                s = get_settings()
                flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 30.0) or 30.0)
            except Exception:
                biz.detail("⚠️ 获取离线任务超时配置失败", exc_info=True)
                flow_timeout = 30.0

            msgs = await asyncio.wait_for(
                c115.handle_cloud115_offline(
                    chat_id=chat_id,
                    urls=urls,
                    wp_path_id_override=wp_path_id_override,
                    user_id=user_id,
                ),
                timeout=flow_timeout if flow_timeout and flow_timeout > 0 else None,
            )
        except asyncio.TimeoutError:
            msgs = [TgOutMessage.plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
        except Exception as e:
            try:
                reason = str(e).strip() or type(e).__name__
            except Exception:
                biz.detail("⚠️ 获取异常原因失败", exc_info=True)
                reason = type(e).__name__
            if len(reason) > 180:
                reason = reason[:178] + "…"
            msgs = [TgOutMessage.plain(f"❌ 提交离线任务失败：{reason}")]

        if not msgs:
            msgs = [TgOutMessage.plain("ℹ️ 已处理（无回执输出）")]
        if mid and msgs:
            first, rest = msgs[0], msgs[1:]
            if first.reply_markup:
                await tg_edit_message_kb(chat_id, mid, first.text, reply_markup=first.reply_markup)
            else:
                await tg_edit_message(chat_id, mid, first.text)
            msgs = rest
        for m in (msgs or []):
            await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)
        return

    try:
        ask_each = (await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == 'ask')
    except Exception:
        biz.detail("⚠️ 获取离线目录选择模式失败", exc_info=True)
        ask_each = False

    if ask_each and urls:
        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
            except Exception:
                biz.detail("⚠️ 编辑加载目录消息失败", exc_info=True)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
            mid = int(processing or 0)
        await c115.start_offdir_picker(chat_id=chat_id, user_id=user_id, urls=urls, edit_message_id=(mid or None))
        return

    mid = int(edit_message_id or 0)
    if mid:
        try:
            await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
        except Exception:
            biz.detail("⚠️ 编辑提交任务消息失败", exc_info=True)
            mid = 0
    if not mid:
        processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
        mid = int(processing or 0)

    try:
        try:
            s = get_settings()
            flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 30.0) or 30.0)
        except Exception:
            biz.detail("⚠️ 获取离线任务超时配置失败", exc_info=True)
            flow_timeout = 30.0
        msgs = await asyncio.wait_for(
            c115.handle_cloud115_offline(chat_id=chat_id, urls=urls, wp_path_id_override=None, user_id=user_id),
            timeout=flow_timeout if flow_timeout and flow_timeout > 0 else None,
        )
    except asyncio.TimeoutError:
        msgs = [TgOutMessage.plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
    except Exception as e:
        try:
            reason = str(e).strip() or type(e).__name__
        except Exception:
            biz.detail("⚠️ 获取异常原因失败", exc_info=True)
            reason = type(e).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
        msgs = [TgOutMessage.plain(f"❌ 提交离线任务失败：{reason}")]

    if not msgs:
        msgs = [TgOutMessage.plain("ℹ️ 已处理（无回执输出）")]

    if mid and msgs:
        first, rest = msgs[0], msgs[1:]
        if first.reply_markup:
            await tg_edit_message_kb(chat_id, mid, first.text, reply_markup=first.reply_markup)
        else:
            await tg_edit_message(chat_id, mid, first.text)
        msgs = rest
    for m in (msgs or []):
        await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)


async def handle_cloud115_offline(*, chat_id: int, user_id: int, chat_type: str, parsed: Dict[str, Any]) -> None:
    urls = parsed.get("urls") or []
    wp_override = parsed.get("wp_path_id")
    await run_cloud115_offline_submit(
        chat_id=chat_id,
        user_id=user_id,
        urls=list(urls or []),
        wp_path_id_override=(int(wp_override) if wp_override else None),
    )


async def handle_cloud115_qrcode_login(*, chat_id: int, user_id: int) -> None:
    await c115.handle_cloud115_qrcode_login(chat_id, user_id)
