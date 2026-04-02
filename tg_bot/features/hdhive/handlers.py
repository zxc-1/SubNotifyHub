"""HDHive URL handler: detect hdhive.com links and show resource menu."""

from __future__ import annotations

import asyncio
import uuid
from importlib import import_module
from types import ModuleType

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_edit_message_kb, tg_send_message, tg_send_message_ret
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.common.url_patterns import is_hdhive_url

from .auth import have_credentials
from .constants import HDHIVE_SCOPE, HDHIVE_SESSION_TTL_SEC

biz = get_biz_logger(__name__)

# Backward-compatible export: the canonical matcher lives in tg_bot.common.url_patterns.

__all__ = ["handle_hdhive_link", "is_hdhive_url"]


def _service_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.service")


def _views_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.views")


async def handle_hdhive_link(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    edit_message_id: int | None = None,
) -> None:
    service = _service_module()
    views = _views_module()
    if not have_credentials():
        if edit_message_id:
            try:
                await tg_edit_message_kb(
                    chat_id,
                    int(edit_message_id),
                    "⚠️ HDHive 未配置账号，请在管理页面 HDHive 标签页配置用户名和密码",
                    reply_markup=None,
                )
                return
            except Exception as e:
                biz.warn_once(
                    "⚠️ 编辑 HDHive 配置提示失败（将降级为发送新消息）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e
                )
        await tg_send_message(chat_id, "⚠️ HDHive 未配置账号，请在管理页面 HDHive 标签页配置用户名和密码")
        return

    biz.info("ℹ️ 收到 HDHive 链接：开始请求页面并解析资源信息。无需操作。", 用户=user_id, 地址=url)
    mid = int(edit_message_id) if edit_message_id else 0
    if mid:
        try:
            await tg_edit_message_kb(chat_id, mid, "⏳ 正在解析资源...", reply_markup=None)
        except Exception as e:
            biz.warn_once("⚠️ 复用 HDHive 会话消息失败（将发送新消息）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            mid = 0
    if not mid:
        mid = await tg_send_message_ret(chat_id, "⏳ 正在解析资源...")

    try:
        group_data, media_info = await asyncio.to_thread(service.fetch_main_page, url)
    except Exception as e:
        biz.fail(
            "❌ 解析 HDHive 页面失败：请求或解析页面时发生异常，无法继续处理该链接。建议检查网络、登录状态或稍后重试。", 用户=user_id, 地址=url, exc_info=True
        )
        if mid:
            await tg_edit_message_kb(chat_id, mid, f"❌ 解析失败: {e}", reply_markup=None)
        return

    if not group_data:
        if mid:
            await tg_edit_message_kb(chat_id, mid, "❌ 未找到资源数据，可能需要重新登录", reply_markup=None)
        return

    has_resources = any(v for v in group_data.values() if v)
    if not has_resources:
        if mid:
            await tg_edit_message_kb(chat_id, mid, "❌ 未找到任何网盘资源", reply_markup=None)
        return

    tok = uuid.uuid4().hex[:8]
    SESSION_MANAGER.create(
        HDHIVE_SCOPE,
        token=tok,
        chat_id=chat_id,
        user_id=user_id,
        message_id=mid or 0,
        data={
            "group_data": group_data,
            "media_info": media_info,
        },
        ttl_sec=HDHIVE_SESSION_TTL_SEC,
        sliding=True,
    )

    text, kb = views.build_main_menu(tok, group_data, media_info)
    if mid:
        await tg_edit_message_kb(chat_id, mid, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)
