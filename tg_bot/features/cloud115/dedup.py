from __future__ import annotations

"""Cloud115 offline dedup confirmation callbacks.

Refactored out of `tg_bot/cloud115_flow_part2.py`.
"""
import logging
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


import asyncio
from typing import Any, Dict

from . import service as core
from tg_bot.common.callback_guard import CALLBACK_GUARD


async def _process_115dup_callback(cb: Dict[str, Any]) -> None:
    """Handle duplicate-confirm callback for Cloud115 offline dedup (3rd+ times)."""
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    from_u = cb.get("from") or {}
    user_id = int(from_u.get("id") or 0)

    data = str(cb.get("data") or "")
    if not data.startswith(core._DUP_CB_PREFIX):
        return

    rest = data[len(core._DUP_CB_PREFIX) :]
    parts = rest.split(":")
    act = parts[0] if parts else ""
    token = parts[1] if len(parts) >= 2 else ""

    if not token:
        await core.tg_answer_callback(qid, "无效")
        return

    row = await asyncio.to_thread(core.get_pending_offline_dup, token)
    if not row:
        await core.tg_answer_callback(qid, "已过期")
        try:
            try:
                await core.tg_clear_keyboard(chat_id, message_id)
            except (RuntimeError, OSError) as e:
                biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
            await core.tg_edit_message_kb(chat_id, message_id, "⚠️ 该确认已过期", reply_markup={"inline_keyboard": []})
        except Exception:
            biz.detail("异常已抑制", exc_info=True)
        return

    if int(row.get("chat_id") or 0) != chat_id or int(row.get("user_id") or 0) != user_id:
        await core.tg_answer_callback(qid, "无权限")
        return

    url = str(row.get("url") or "").strip()
    cnt = int(row.get("cnt") or 0)
    title, brief = core._offline_title_and_brief(url)

    if act == "skip":
        guard_key = f"115dup:{chat_id}:{message_id}:skip:{token}"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=120.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            await asyncio.to_thread(core.delete_pending_offline_dup, token)
            await core.tg_answer_callback(qid, "已跳过")
            try:
                text = core._render_magnet_receipt_card(
                    top1="⏭️ 已跳过重复链接",
                    top2=f"🧾 重复第{cnt}次，已跳过",
                    title=title,
                    title_or_guess=title or brief,
                    url=url,
                    chat_id=chat_id,
                    user_id=user_id,
                    dedup_text=(f"第{cnt}次已跳过" if cnt else "已跳过"),
                )
                await core.tg_edit_message_kb(chat_id, message_id, text, reply_markup=core._copy_link_kb(url, chat_id, user_id))
            except Exception:
                biz.detail("异常已抑制", exc_info=True)
            return

    if act != "force":
        await core.tg_answer_callback(qid, "未知操作")
        return

    guard_key = f"115dup:{chat_id}:{message_id}:force:{token}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
        if not ok:
            await core.tg_answer_callback(qid, "处理中，请勿重复点击")
            return

        # force submit
        await core.tg_answer_callback(qid, "提交中…")
        try:
            text = core._render_magnet_receipt_card(
                top1=f"📥 正在强制提交（重复第{cnt}次）…",
                top2="请稍候",
                title=title,
                title_or_guess=title or brief,
                url=url,
                chat_id=chat_id,
                user_id=user_id,
                dedup_text=(f"重复第{cnt}次，强制中"),
            )
            await core.tg_edit_message_kb(chat_id, message_id, text, reply_markup=core._copy_link_kb(url, chat_id, user_id))
        except Exception:
            biz.detail("异常已抑制", exc_info=True)

        s = core.get_settings()
        cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
        if not cookie:
            await asyncio.to_thread(core.delete_pending_offline_dup, token)
            try:
                await core.tg_clear_keyboard(chat_id, message_id)
            except (RuntimeError, OSError) as e:
                biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
            await core.tg_edit_message_kb(
                chat_id,
                message_id,
                "❌ 未配置 CLOUD115_COOKIE，请先 /115login 扫码登录",
                reply_markup={"inline_keyboard": []},
            )
            return

        cl = core.Cloud115Client(cookie)
        try:
            wp_id = row.get("wp_path_id")
            wp_path_id: int | None = None
            try:
                if wp_id is not None and int(wp_id) > 0:
                    wp_path_id = int(wp_id)
            except (ValueError, TypeError) as e:
                biz.detail("工作路径 ID 转换失败（已忽略）", input=wp_id, reason=type(e).__name__)
                wp_path_id = None

            if wp_path_id is None:
                try:
                    _mode, wp, _label = await core._cloud115_resolve_wp_path_id(cl)
                    wp_int = int(wp or 0)
                    wp_path_id = wp_int if wp_int > 0 else None
                except (ValueError, TypeError, RuntimeError) as e:
                    biz.detail("解析工作路径失败（已忽略）", reason=type(e).__name__)
                    wp_path_id = None

            resp = await cl.add_offline_url(url, wp_path_id=wp_path_id)
            task_hint = core._extract_task_hint_from_resp(resp)
            try:
                t_resp = core._extract_title_from_resp(resp)
                if isinstance(t_resp, str) and t_resp.strip():
                    title = t_resp.strip()
            except Exception:
                biz.detail("异常已抑制", exc_info=True)
            await asyncio.to_thread(core.delete_pending_offline_dup, token)
            text = core._render_magnet_receipt_card(
                top1="✅ 已提交离线任务（强制）",
                top2=f"➕ 已创建离线任务（{task_hint}）",
                title=title,
                title_or_guess=title or brief,
                url=url,
                chat_id=chat_id,
                user_id=user_id,
                dedup_text=(f"重复第{cnt}次，强制"),
            )
            await core.tg_edit_message_kb(chat_id, message_id, text, reply_markup=core._copy_link_kb(url, chat_id, user_id))
        except Exception as e:
            await asyncio.to_thread(core.delete_pending_offline_dup, token)
            reason = str(e).strip() or "失败"
            if len(reason) > 120:
                reason = reason[:118] + "…"
            text = core._render_magnet_receipt_card(
                top1="❌ 强制提交失败",
                top2=f"⚠️ 原因：{reason}",
                title=title,
                title_or_guess=title or brief,
                url=url,
                chat_id=chat_id,
                user_id=user_id,
                dedup_text=(f"重复第{cnt}次，强制失败"),
            )
            try:
                await core.tg_edit_message_kb(chat_id, message_id, text, reply_markup=core._copy_link_kb(url, chat_id, user_id))
            except Exception:
                biz.detail("异常已抑制", exc_info=True)
        finally:
            try:
                await cl.close()
            except Exception:
                biz.detail("异常已抑制", exc_info=True)
