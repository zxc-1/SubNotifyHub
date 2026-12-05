"""HDHive URL handler: detect HDHive links (re0.me, legacy hdhive.com) and show resource menu."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from enum import StrEnum
from html import escape
from importlib import import_module
from types import ModuleType

from application.usecases.subscription_entrypoints import get_native_subscription_backend, library_actor, native_selected
from core.logging import get_biz_logger
from domain.media_workflows.errors import MediaWorkflowError
from ports.tg_bot_api import tg_edit_message_kb, tg_send_message, tg_send_message_ret
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.common.url_patterns import canonical_hdhive_url, is_hdhive_url

from .auth import have_credentials
from .constants import HDHIVE_SCOPE, HDHIVE_SESSION_TTL_SEC

biz = get_biz_logger(__name__)

# Backward-compatible export: the canonical matcher lives in tg_bot.common.url_patterns.

__all__ = [
    "HDHiveHandleStatus",
    "handle_hdhive_link",
    "handle_hdhive_link_result",
    "is_hdhive_url",
]


class HDHiveHandleStatus(StrEnum):
    SUCCESS = "success"
    ACTION_REQUIRED = "action_required"
    FAILURE = "failure"


def _service_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.service")


def _views_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.views")


async def _send_hdhive_config_missing(chat_id: int, edit_message_id: int | None) -> None:
    text = "⚠️ HDHive 未配置账号，请在管理页面 HDHive 标签页配置用户名和密码"
    if edit_message_id:
        try:
            await tg_edit_message_kb(chat_id, int(edit_message_id), text, reply_markup=None)
            return
        except Exception as e:
            biz.warn_once(
                "⚠️ 编辑 HDHive 配置提示失败（将降级为发送新消息）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=e,
            )
    await tg_send_message(chat_id, text)


async def _ensure_hdhive_progress_message(chat_id: int, edit_message_id: int | None) -> int:
    mid = int(edit_message_id) if edit_message_id else 0
    if mid:
        try:
            await tg_edit_message_kb(chat_id, mid, "⏳ 正在解析资源...", reply_markup=None)
            return mid
        except Exception as e:
            biz.warn_once("⚠️ 复用 HDHive 会话消息失败（将发送新消息）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
    return await tg_send_message_ret(chat_id, "⏳ 正在解析资源...")


async def _fetch_hdhive_page(fetch_main_page: Callable[[str], tuple[dict, dict]], *, url: str) -> tuple[dict, dict] | Exception:
    try:
        return await asyncio.to_thread(fetch_main_page, url)
    except Exception as e:
        return e


async def _validate_hdhive_resources(*, chat_id: int, mid: int, group_data: dict) -> bool:
    if not group_data:
        await tg_edit_message_kb(chat_id, mid, "❌ 未找到资源数据，可能需要重新登录", reply_markup=None)
        return False
    if not any(value for value in group_data.values() if value):
        await tg_edit_message_kb(chat_id, mid, "❌ 未找到任何网盘资源", reply_markup=None)
        return False
    return True


def _create_hdhive_session(
    *,
    chat_id: int,
    user_id: int,
    mid: int,
    group_data: dict,
    media_info: dict,
) -> str:
    token = uuid.uuid4().hex[:8]
    SESSION_MANAGER.create(
        HDHIVE_SCOPE,
        token=token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=mid or 0,
        data={"group_data": group_data, "media_info": media_info},
        ttl_sec=HDHIVE_SESSION_TTL_SEC,
        sliding=True,
    )
    return token


def _create_hdhive_retry_session(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    mid: int,
    url: str,
) -> str:
    token = uuid.uuid4().hex[:8]
    SESSION_MANAGER.create(
        HDHIVE_SCOPE,
        token=token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=mid or 0,
        data={"retry_url": url, "chat_type": chat_type},
        ttl_sec=HDHIVE_SESSION_TTL_SEC,
        sliding=True,
    )
    return token


async def _render_hdhive_main_menu(
    build_main_menu: Callable[[str, dict, dict], tuple[str, object]],
    *,
    chat_id: int,
    mid: int,
    token: str,
    group_data: dict,
    media_info: dict,
) -> None:
    text, kb = build_main_menu(token, group_data, media_info)
    if mid:
        await tg_edit_message_kb(chat_id, mid, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


def native_manual_resource():
    backend = get_native_subscription_backend()
    service = getattr(backend, "manual_resources", None)
    if service is None:
        raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "原生 HDHive 手工资源服务不可用")
    return service


async def _native_quote(*, chat_id: int, user_id: int, url: str, edit_message_id: int | None) -> HDHiveHandleStatus:
    try:
        result = await native_manual_resource().preview(library_actor("tg", str(user_id)), chat_id=chat_id, url=url)
    except MediaWorkflowError as exc:
        tips = {
            "HDHIVE_MEDIA_ID_REQUIRED": "此影片页面缺少可核验的 TMDB 身份，请发送具体的 HDHive 资源链接。",
            "SEARCH_PROTOCOL_UNVERIFIED": "当前 HDHive OpenAPI 主机尚未核验。",
            "SEARCH_AUTH_REQUIRED": "请在管理端核对 HDHive 的 OAuth 授权。",
        }
        text = f"⚠️ {tips.get(exc.code, '暂时无法读取 HDHive 资源。')}（{exc.code}）"
        markup = None
        status = HDHiveHandleStatus.FAILURE
    else:
        prefix = str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HDHIVE)
        items = result["items"][:8]
        text = "请选择一个 HDHive 资源。每次确认只授权所选资源及显示的积分上限。"
        buttons = []
        for item in items:
            cost = item["cost"]
            label = "取得已有链接" if item["access_state"] == "ready" else f"确认解锁（上限 {cost} 积分）"
            title = escape(item["title"][:48])
            buttons.append([{"text": f"{label} · {title}", "callback_data": f"{prefix}native-confirm:{item['quote_ref']}"}])
        if any(item["cost"] == 0 and item["access_state"] == "locked" for item in items):
            text += "\n0 积分的操作仍可能占用免费解锁次数。"
        markup = {"inline_keyboard": buttons}
        status = HDHiveHandleStatus.ACTION_REQUIRED
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=markup)
    else:
        await tg_send_message(chat_id, text, reply_markup=markup)
    return status


async def handle_hdhive_link_result(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    edit_message_id: int | None = None,
) -> HDHiveHandleStatus:
    if native_selected():
        return await _native_quote(chat_id=chat_id, user_id=user_id, url=url, edit_message_id=edit_message_id)

    service = _service_module()
    views = _views_module()
    if not have_credentials():
        await _send_hdhive_config_missing(chat_id, edit_message_id)
        return HDHiveHandleStatus.FAILURE

    # 升级前存下的会话里可能还是旧域名 hdhive.com：重试和「打开 HDHive 完成验证」按钮都用现在的域名
    url = canonical_hdhive_url(url) or url
    biz.info("ℹ️ 收到 HDHive 链接：开始请求页面并解析资源信息。无需操作。", 用户=user_id, 地址=url)
    mid = await _ensure_hdhive_progress_message(chat_id, edit_message_id)
    fetched = await _fetch_hdhive_page(service.fetch_main_page, url=url)
    if isinstance(fetched, Exception):
        challenge_error = getattr(service, "HDHiveSecurityChallengeRequired", None)
        if isinstance(challenge_error, type) and isinstance(fetched, challenge_error):
            token = _create_hdhive_retry_session(
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                mid=mid,
                url=url,
            )
            text, kb = views.build_security_challenge_prompt(token, url)
            await tg_edit_message_kb(chat_id, mid, text, reply_markup=kb)
            return HDHiveHandleStatus.ACTION_REQUIRED

        biz.fail(
            "❌ 解析 HDHive 页面失败：请求或解析页面时发生异常，无法继续处理该链接。建议检查网络、登录状态或稍后重试。",
            用户=user_id,
            地址=url,
            exc_info=(type(fetched), fetched, fetched.__traceback__),
        )
        await tg_edit_message_kb(chat_id, mid, f"❌ 解析失败: {fetched}", reply_markup=None)
        return HDHiveHandleStatus.FAILURE
    group_data, media_info = fetched
    if not await _validate_hdhive_resources(chat_id=chat_id, mid=mid, group_data=group_data):
        return HDHiveHandleStatus.FAILURE
    token = _create_hdhive_session(chat_id=chat_id, user_id=user_id, mid=mid, group_data=group_data, media_info=media_info)
    await _render_hdhive_main_menu(views.build_main_menu, chat_id=chat_id, mid=mid, token=token, group_data=group_data, media_info=media_info)
    return HDHiveHandleStatus.SUCCESS


async def handle_hdhive_link(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    edit_message_id: int | None = None,
) -> bool:
    """Backward-compatible boolean facade for callers that do not aggregate status."""

    status = await handle_hdhive_link_result(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        url=url,
        edit_message_id=edit_message_id,
    )
    return status is HDHiveHandleStatus.SUCCESS
