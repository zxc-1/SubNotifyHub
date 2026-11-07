"""Cloud115 offline dedup confirmation callbacks.

一条重复确认（「跳过」/「仍然提交」）只处理一次：处理过的记在 _HANDLED 里，晚到的点击只回一句「已处理过」，
不再把回执改成「该确认已过期」。最终回执走 deliver_receipt，编辑结果说不准时改发一条新回执。
"""

from __future__ import annotations

import asyncio
import time
from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client
from tg_bot.common.callback_guard import CALLBACK_GUARD

from .flow_types import Cloud115DupCallbackContext

biz = get_biz_logger(__name__)

# 已处理的确认记 30 分钟，和待确认记录的清理时长一致（offline_submit_dedup 新建提示时清掉 1800 秒前的记录）。
# 最终回执会把按钮换成「复制链接」，晚到的点击只出现在换掉之前；过了 30 分钟还点得到的只剩改发后没删掉的旧消息，按过期处理即可。
_HANDLED_TTL_SECONDS = 1800.0
_HANDLED: Dict[str, float] = {}
_HANDLED_ANSWER = "已处理过，无需再点"
_monotonic = time.monotonic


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


def _receipt_module():
    return import_module("tg_bot.common.receipt")


def _submit_flow_module():
    return import_module("tg_bot.features.cloud115.offline_submit_flow")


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


def _mark_handled(token: str) -> None:
    now = _monotonic()
    for stale in [t for t, at in _HANDLED.items() if now - at > _HANDLED_TTL_SECONDS]:
        _HANDLED.pop(stale, None)
    _HANDLED[token] = now


def _was_handled(token: str) -> bool:
    at = _HANDLED.get(token)
    return at is not None and _monotonic() - at <= _HANDLED_TTL_SECONDS


def reset_handled_prompts() -> None:
    """清空「已处理」记录（测试隔离用）。"""
    _HANDLED.clear()


async def _drop_pending(token: str) -> None:
    """结果已定：先记为已处理，再删待确认记录；删不掉不影响回执，也不会让晚到的点击重跑。"""
    _mark_handled(token)
    try:
        await asyncio.to_thread(_offline_table_module().delete_pending_offline_dup, token)
    except Exception as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：删除待确认记录失败。结果已定，再点只会提示已处理；残留记录会在之后新建重复确认时清掉。",
            原因=type(e).__name__,
        )


async def _deliver_final(ctx: Cloud115DupCallbackContext, text: str, *, reply_markup: Optional[dict] = None) -> None:
    tg_api = _tg_bot_api_module()

    async def _edit() -> Any:
        return await tg_api.tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup=reply_markup or {"inline_keyboard": []})

    await _receipt_module().deliver_receipt(
        chat_id=ctx.chat_id,
        message_id=ctx.message_id,
        text=text,
        edit=_edit,
        scope="cloud115.dedup",
        reply_markup=reply_markup,
    )


def _resolve_title(row: Dict[str, Any]) -> tuple[str, str, int]:
    url = str(row.get("url") or "").strip()
    cnt = int(row.get("cnt") or 0)
    try:
        title, brief = _extract_module()._offline_title_and_brief(url)
    except Exception:
        # 以前这里抛出就整个回调失败：确认按钮留着，点多少次都一样
        biz.warn_once("⚠️ 非关键异常已忽略：从链接解析标题失败，回执里的标题留空。", exc_info=True)
        title, brief = "", ""
    return title, brief, cnt


def _render_card(**fields: Any) -> str:
    """渲染回执卡片；出错时退回几行纯文本：结果已定（已经提交或已经跳过），不能因为排版出错就没有回执。"""
    try:
        return _templates_module()._render_magnet_receipt_card(**fields)
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：回执卡片渲染失败，改用纯文本回执。", exc_info=True)
        return "\n".join(str(fields.get(name) or "") for name in ("top1", "top2", "url") if fields.get(name))


def _copy_kb(url: str, chat_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """「复制链接」按钮（要登记一个会话）；登记失败只少这个按钮，回执照发。"""
    try:
        return _templates_module()._copy_link_kb(url, chat_id, user_id)
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：生成「复制链接」按钮失败，回执不带这个按钮。", exc_info=True)
        return None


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


async def _load_open_prompt(ctx: Cloud115DupCallbackContext, action: str, token: str) -> Optional[Dict[str, Any]]:
    """取出还没处理的确认记录；已处理、已过期、别人点的、未知操作都在这里回复并返回 None。"""
    tg_api = _tg_bot_api_module()
    if _was_handled(token):
        # 先认已处理再查记录：结果已定后记录已删，晚到的点击（不管谁点的）不能被当成过期把回执改掉
        await tg_api.tg_answer_callback(ctx.qid, _HANDLED_ANSWER)
        return None
    row = await asyncio.to_thread(_offline_table_module().get_pending_offline_dup, token)
    if not row:
        await _expire_prompt(ctx)
        return None
    if int(row.get("chat_id") or 0) != ctx.chat_id or int(row.get("user_id") or 0) != ctx.user_id:
        await tg_api.tg_answer_callback(ctx.qid, "无权限")
        return None
    if action not in {"skip", "force"}:
        await tg_api.tg_answer_callback(ctx.qid, "未知操作")
        return None
    return row


async def _handle_skip(ctx: Cloud115DupCallbackContext, *, token: str, row: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    title, brief, cnt = _resolve_title(row)
    url = str(row.get("url") or "")
    await _drop_pending(token)
    await tg_api.tg_answer_callback(ctx.qid, "已跳过")
    await _deliver_final(
        ctx,
        _render_card(
            top1="⏭️ 已跳过重复链接",
            top2=f"🧾 重复第{cnt}次，已跳过",
            title=title,
            title_or_guess=title or brief,
            url=url,
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            dedup_text=(f"第{cnt}次已跳过" if cnt else "已跳过"),
        ),
        reply_markup=_copy_kb(url, ctx.chat_id, ctx.user_id),
    )


async def _handle_missing_cookie(ctx: Cloud115DupCallbackContext, *, token: str) -> None:
    tg_api = _tg_bot_api_module()
    await _drop_pending(token)
    try:
        await tg_api.tg_clear_keyboard(ctx.chat_id, ctx.message_id)
    except (OSError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            message_id=ctx.message_id,
            原因=type(e).__name__,
        )
    await _deliver_final(ctx, "❌ 未配置 CLOUD115_COOKIE，请先 /115login 扫码登录")


def _failure_reason(exc: BaseException) -> str:
    reason = str(exc).strip() or "失败"
    return reason if len(reason) <= 120 else reason[:118] + "…"


async def _close_client(client: Any) -> None:
    try:
        await client.close()
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：关闭 115 客户端失败，不影响已显示的结果。", exc_info=True)


async def _submit_force(cookie: str, url: str, row: Dict[str, Any]) -> tuple[Any, str, bool]:
    """提交到 115，返回 (响应, 失败原因, 结果不确定)；失败原因为空即提交成功。客户端构造和目录解析出错也算提交失败。

    提交的链接和正常提交一样规范过（磁力只留 btih）；磁力里找不到 btih 时不提交，直接算失败。
    链接交给 115 以后超时算结果不确定：请求可能已经到了 115，任务可能已经建上。
    """
    flow = _submit_flow_module()
    submit_url, _key, bad_link = flow.canonical_submit_url(url)
    if bad_link:
        return None, bad_link, False
    client: Optional[Cloud115Client] = None
    handed_over = False
    try:
        client = Cloud115Client(cookie)
        wp_path_id = await _resolve_force_wp_path_id(client, row)
        handed_over = True
        return await client.add_offline_url(submit_url, wp_path_id=wp_path_id), "", False
    except Exception as e:
        if handed_over and flow.is_uncertain_submit_error(e):
            biz.warn("⚠️ 强制提交重复链接时 115 没有及时回应：任务可能已经建上，回执请用户先到 115 离线列表确认。", 原因=type(e).__name__)
            return None, flow.UNCERTAIN_SUBMIT_REASON, True
        biz.warn("⚠️ 强制提交重复链接失败：原因已写进回执。建议：按回执里的原因检查 115 登录状态和网络后，再重新发送链接。", 原因=type(e).__name__)
        return None, _failure_reason(e), False
    finally:
        if client is not None:
            await _close_client(client)


def _describe_submission(response: Any, title: str) -> tuple[Any, str]:
    """从提交成功的响应取任务提示和标题；解析出错只影响显示，不算提交失败。"""
    try:
        task_hint = _extract_module()._extract_task_hint_from_resp(response)
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：解析离线任务提示失败，回执改显示「已进入队列」。", exc_info=True)
        task_hint = "已进入队列"
    try:
        response_title = _offline_submit_resp_module().extract_title_from_resp(response)
        if isinstance(response_title, str) and response_title.strip():
            title = response_title.strip()
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：解析响应标题失败，回执沿用链接里的标题。", exc_info=True)
    return task_hint, title


async def _handle_force(ctx: Cloud115DupCallbackContext, *, token: str, row: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    url = str(row.get("url") or "").strip()
    title, brief, cnt = _resolve_title(row)

    def _card(card_title: str, *, top1: str, top2: str, dedup_text: str) -> str:
        return _render_card(
            top1=top1,
            top2=top2,
            title=card_title,
            title_or_guess=card_title or brief,
            url=url,
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            dedup_text=dedup_text,
        )

    def _copy_kb_now() -> Optional[Dict[str, Any]]:
        # 复制链接按钮从生成键盘时起 15 分钟有效，最终回执重新生成一次
        return _copy_kb(url, ctx.chat_id, ctx.user_id)

    await tg_api.tg_answer_callback(ctx.qid, "提交中…")
    progress = _card(title, top1=f"📥 正在强制提交（重复第{cnt}次）…", top2="请稍候", dedup_text=f"重复第{cnt}次，强制中")
    await _safe_edit_message(ctx, progress, reply_markup=_copy_kb_now())
    cookie = _persistence_module().current_cloud115_cookie()
    if not cookie:
        await _handle_missing_cookie(ctx, token=token)
        return
    try:
        response, reason, uncertain = await _submit_force(cookie, url, row)
    except asyncio.CancelledError:
        # 只有服务停止时提交才会被取消：115 可能已经收到，不能说成功也不能说失败。只编辑一次、不改发，不拖慢停机。
        interrupted = _card(
            title, top1="⚠️ 提交途中服务停止", top2="不确定 115 有没有收到：先到 115 离线列表看看，没有再重发链接", dedup_text=f"重复第{cnt}次，结果不确定"
        )
        await _safe_edit_message(ctx, interrupted, reply_markup=_copy_kb_now())
        raise
    if reason:
        await _drop_pending(token)
        if uncertain:
            failed = _card(title, top1="⚠️ 提交结果不确定", top2=f"⚠️ {reason}", dedup_text=f"重复第{cnt}次，结果不确定")
        else:
            failed = _card(title, top1="❌ 强制提交失败", top2=f"⚠️ 原因：{reason}", dedup_text=f"重复第{cnt}次，强制失败")
        await _deliver_final(ctx, failed, reply_markup=_copy_kb_now())
        return
    task_hint, shown_title = _describe_submission(response, title)
    await _drop_pending(token)
    done = _card(shown_title, top1="✅ 已提交离线任务（强制）", top2=f"➕ 已创建离线任务（{task_hint}）", dedup_text=f"重复第{cnt}次，强制")
    await _deliver_final(ctx, done, reply_markup=_copy_kb_now())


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

    row = await _load_open_prompt(ctx, action, token)
    if row is None:
        return

    ttl = 120.0 if action == "skip" else 300.0
    # 锁按确认记录加，不带操作：跳过和强制提交是同一条确认的两个结果，只能有一个先拿到锁
    guard_key = f"115dup:{ctx.chat_id}:{ctx.message_id}:{token}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=ttl) as ok:
        if not ok:
            await tg_api.tg_answer_callback(ctx.qid, "处理中，请勿重复点击")
            return
        if _was_handled(token):
            # 读记录时上一下还没处理完，等拿到锁它已经处理完了
            await tg_api.tg_answer_callback(ctx.qid, _HANDLED_ANSWER)
            return
        if action == "skip":
            await _handle_skip(ctx, token=token, row=row)
            return
        await _handle_force(ctx, token=token, row=row)


async def _process_115dup_callback(cb: Dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115dup_callback(cb)
