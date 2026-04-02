"""Cloud115 offline dedup confirmation callbacks."""

from __future__ import annotations

import asyncio
from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client
from tg_bot.common.callback_guard import CALLBACK_GUARD

from .flow_types import Cloud115DupCallbackContext

biz = get_biz_logger(__name__)


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _callback_flows_module():
    return import_module("tg_bot.features.cloud115.callback_flows")


def _persistence_module():
    return import_module("tg_bot.features.cloud115.persistence")


def _tg_bot_api_module():
    return import_module("ports.tg_bot_api")


def _extract_module():
    return import_module("tg_bot.features.cloud115.extract")


def _templates_module():
    return import_module("tg_bot.features.cloud115.templates")


def _offline_submit_resp_module():
    return import_module("tg_bot.features.cloud115.offline_submit_resp")


def _offline_table_module():
    return import_module("tg_bot.storage.tables.offline")


def _dup_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.C115_DUP)


def _build_context(cb: Dict[str, Any]) -> Cloud115DupCallbackContext:
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    user = cb.get("from") or {}
    return Cloud115DupCallbackContext(
        qid=str(cb.get("id") or ""),
        data=str(cb.get("data") or ""),
        chat_id=int(chat.get("id") or 0),
        message_id=int(msg.get("message_id") or 0),
        user_id=int(user.get("id") or 0),
    )


def _parse_action(data: str) -> tuple[str, str]:
    prefix = _dup_cb_prefix()
    if not data.startswith(prefix):
        return "", ""
    rest = data[len(prefix) :]
    parts = rest.split(":")
    return (parts[0] if parts else "", parts[1] if len(parts) >= 2 else "")


async def _safe_edit_message(ctx: Cloud115DupCallbackContext, text: str, *, reply_markup: Optional[dict] = None) -> None:
    tg_api = _tg_bot_api_module()
    try:
        await tg_api.tg_edit_message_kb(
            ctx.chat_id,
            ctx.message_id,
            text,
            reply_markup=reply_markup or {"inline_keyboard": []},
        )
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


async def _expire_prompt(ctx: Cloud115DupCallbackContext) -> None:
    tg_api = _tg_bot_api_module()
    await tg_api.tg_answer_callback(ctx.qid, "已过期")
    try:
        await tg_api.tg_clear_keyboard(ctx.chat_id, ctx.message_id)
    except (OSError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            message_id=ctx.message_id,
            原因=type(e).__name__,
        )
    await _safe_edit_message(ctx, "⚠️ 该确认已过期")


def _resolve_title(row: Dict[str, Any]) -> tuple[str, str, int]:
    url = str(row.get("url") or "").strip()
    cnt = int(row.get("cnt") or 0)
    title, brief = _extract_module()._offline_title_and_brief(url)
    return title, brief, cnt


async def _resolve_force_wp_path_id(client: Any, row: Dict[str, Any]) -> Optional[int]:
    wp_id = row.get("wp_path_id")
    try:
        if wp_id is not None and int(wp_id) > 0:
            return int(wp_id)
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：工作路径 ID 转换失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            input=wp_id,
            原因=type(e).__name__,
        )
    try:
        _mode, wp, _label = await _persistence_module()._cloud115_resolve_wp_path_id(client)
        wp_path_id = int(wp or 0)
        return wp_path_id if wp_path_id > 0 else None
    except (RuntimeError, TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：解析工作路径失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
        )
        return None


async def _handle_skip(ctx: Cloud115DupCallbackContext, *, token: str, row: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    title, brief, cnt = _resolve_title(row)
    await asyncio.to_thread(_offline_table_module().delete_pending_offline_dup, token)
    await tg_api.tg_answer_callback(ctx.qid, "已跳过")
    await _safe_edit_message(
        ctx,
        _templates_module()._render_magnet_receipt_card(
            top1="⏭️ 已跳过重复链接",
            top2=f"🧾 重复第{cnt}次，已跳过",
            title=title,
            title_or_guess=title or brief,
            url=str(row.get("url") or ""),
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            dedup_text=(f"第{cnt}次已跳过" if cnt else "已跳过"),
        ),
        reply_markup=_templates_module()._copy_link_kb(
            str(row.get("url") or ""),
            ctx.chat_id,
            ctx.user_id,
        ),
    )


async def _handle_missing_cookie(ctx: Cloud115DupCallbackContext, *, token: str) -> None:
    tg_api = _tg_bot_api_module()
    await asyncio.to_thread(_offline_table_module().delete_pending_offline_dup, token)
    try:
        await tg_api.tg_clear_keyboard(ctx.chat_id, ctx.message_id)
    except (OSError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            message_id=ctx.message_id,
            原因=type(e).__name__,
        )
    await _safe_edit_message(ctx, "❌ 未配置 CLOUD115_COOKIE，请先 /115login 扫码登录")


async def _handle_force(ctx: Cloud115DupCallbackContext, *, token: str, row: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    url = str(row.get("url") or "").strip()
    title, brief, cnt = _resolve_title(row)
    await tg_api.tg_answer_callback(ctx.qid, "提交中…")
    await _safe_edit_message(
        ctx,
        _templates_module()._render_magnet_receipt_card(
            top1=f"📥 正在强制提交（重复第{cnt}次）…",
            top2="请稍候",
            title=title,
            title_or_guess=title or brief,
            url=url,
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            dedup_text=f"重复第{cnt}次，强制中",
        ),
        reply_markup=_templates_module()._copy_link_kb(url, ctx.chat_id, ctx.user_id),
    )
    cookie = _persistence_module().current_cloud115_cookie()
    if not cookie:
        await _handle_missing_cookie(ctx, token=token)
        return

    client = Cloud115Client(cookie)
    try:
        wp_path_id = await _resolve_force_wp_path_id(client, row)
        response = await client.add_offline_url(url, wp_path_id=wp_path_id)
        task_hint = _extract_module()._extract_task_hint_from_resp(response)
        try:
            response_title = _offline_submit_resp_module().extract_title_from_resp(response)
            if isinstance(response_title, str) and response_title.strip():
                title = response_title.strip()
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                exc_info=True,
            )
        await asyncio.to_thread(_offline_table_module().delete_pending_offline_dup, token)
        await _safe_edit_message(
            ctx,
            _templates_module()._render_magnet_receipt_card(
                top1="✅ 已提交离线任务（强制）",
                top2=f"➕ 已创建离线任务（{task_hint}）",
                title=title,
                title_or_guess=title or brief,
                url=url,
                chat_id=ctx.chat_id,
                user_id=ctx.user_id,
                dedup_text=f"重复第{cnt}次，强制",
            ),
            reply_markup=_templates_module()._copy_link_kb(url, ctx.chat_id, ctx.user_id),
        )
    except Exception as e:
        await asyncio.to_thread(_offline_table_module().delete_pending_offline_dup, token)
        reason = str(e).strip() or "失败"
        if len(reason) > 120:
            reason = reason[:118] + "…"
        await _safe_edit_message(
            ctx,
            _templates_module()._render_magnet_receipt_card(
                top1="❌ 强制提交失败",
                top2=f"⚠️ 原因：{reason}",
                title=title,
                title_or_guess=title or brief,
                url=url,
                chat_id=ctx.chat_id,
                user_id=ctx.user_id,
                dedup_text=f"重复第{cnt}次，强制失败",
            ),
            reply_markup=_templates_module()._copy_link_kb(url, ctx.chat_id, ctx.user_id),
        )
    finally:
        try:
            await client.close()
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                exc_info=True,
            )


async def _process_115dup_callback_impl(cb: Dict[str, Any]) -> None:
    """Handle duplicate-confirm callback for Cloud115 offline dedup (3rd+ times)."""
    tg_api = _tg_bot_api_module()
    ctx = _build_context(cb)
    action, token = _parse_action(ctx.data)
    if not action:
        return
    if not token:
        await tg_api.tg_answer_callback(ctx.qid, "无效")
        return

    row = await asyncio.to_thread(_offline_table_module().get_pending_offline_dup, token)
    if not row:
        await _expire_prompt(ctx)
        return
    if int(row.get("chat_id") or 0) != ctx.chat_id or int(row.get("user_id") or 0) != ctx.user_id:
        await tg_api.tg_answer_callback(ctx.qid, "无权限")
        return
    if action not in {"skip", "force"}:
        await tg_api.tg_answer_callback(ctx.qid, "未知操作")
        return

    ttl = 120.0 if action == "skip" else 300.0
    guard_key = f"115dup:{ctx.chat_id}:{ctx.message_id}:{action}:{token}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=ttl) as ok:
        if not ok:
            await tg_api.tg_answer_callback(ctx.qid, "处理中，请勿重复点击")
            return
        if action == "skip":
            await _handle_skip(ctx, token=token, row=row)
            return
        await _handle_force(ctx, token=token, row=row)


async def _process_115dup_callback(cb: Dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115dup_callback(cb)
