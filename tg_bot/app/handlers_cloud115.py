from __future__ import annotations

import asyncio
import importlib
from collections.abc import Awaitable
from typing import Any, Dict, List, Optional, TypeVar

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_edit_message, tg_edit_message_kb, tg_send_message_ret

biz = get_biz_logger(__name__)

T = TypeVar("T")


def _cloud115_feature_module():
    return importlib.import_module("tg_bot.features.cloud115")


def _storage_module():
    return importlib.import_module("tg_bot.storage")


def _outmsg_module():
    return importlib.import_module("tg_bot.common.outmsg")


def _session_manager_module():
    return importlib.import_module("tg_bot.common.session_manager")


def get_lixian_dir_pick_mode(*args: Any, **kwargs: Any) -> Any:
    return _storage_module().get_lixian_dir_pick_mode(*args, **kwargs)


def _session_manager():
    sentinel = object()
    override = globals().get("SESSION_MANAGER", sentinel)
    if override is not sentinel:
        return override
    return _session_manager_module().SESSION_MANAGER


def _outmsg_cls():
    sentinel = object()
    override = globals().get("TgOutMessage", sentinel)
    if override is not sentinel:
        return override
    return _outmsg_module().TgOutMessage


def __getattr__(name: str):
    if name == "SESSION_MANAGER":
        return _session_manager()
    if name == "TgOutMessage":
        return _outmsg_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"SESSION_MANAGER", "TgOutMessage"})


def _build_submit_contract(
    *,
    job_id: Optional[str],
    error_code: Optional[str],
    messages: List[Any],
    processing_message_id: Optional[int],
    terminal: bool,
) -> Dict[str, Any]:
    return {
        "job_id": str(job_id or ""),
        "error_code": error_code,
        "messages": list(messages or []),
        "processing_message_id": int(processing_message_id) if processing_message_id else None,
        "terminal": bool(terminal),
    }


async def run_cloud115_offline_submit(
    *,
    chat_id: int,
    user_id: int,
    urls: List[str],
    wp_path_id_override: Optional[int],
    edit_message_id: Optional[int] = None,
    job_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Submit offline urls to 115, preserving v14 behavior (dir pick / edit processing)."""
    urls = list(urls or [])
    if not urls:
        return _build_submit_contract(job_id=job_id, error_code="empty_receipt", messages=[], processing_message_id=None, terminal=True)

    def _fmt(text: str) -> str:
        # Keep user messages clean. Correlation IDs live in logs.
        return str(text or "")

    async def _await_with_soft_budget(coro: Awaitable[T], *, mid: int, soft_sec: float, hard_sec: float) -> tuple[T, None] | tuple[list[Any], str]:
        """Run offline submit with a soft budget (UX) and a hard budget (safety).

        - soft timeout: update TG message with "后台继续" but do NOT cancel.
        - hard timeout: cancel and return timeout message.
        """

        task = asyncio.create_task(coro, name=f"cloud115_offline:{mid or chat_id}:{job_id or ''}")
        # 1) Try soft budget first (do not cancel on timeout).
        if soft_sec and soft_sec > 0:
            try:
                return await asyncio.wait_for(asyncio.shield(task), timeout=float(soft_sec)), None
            except asyncio.TimeoutError:
                if mid:
                    try:
                        await tg_edit_message(
                            chat_id,
                            mid,
                            _fmt(f"📥 ⏳ 已运行 {int(soft_sec)}s 仍未完成，将继续在后台提交…\n你可以先去做别的，完成后我会在本条消息更新结果。"),
                        )
                    except Exception:
                        biz.warn_once(
                            "⚠️ 更新离线提交超时提示失败：已忽略（不影响主流程）。建议检查 TG 出站/消息是否被删除。",
                            key=f"cloud115_offline:soft_budget:{chat_id}:{mid}",
                            exc_info=True,
                        )

        # 2) Hard budget (safety cap)
        try:
            if hard_sec and hard_sec > 0:
                return await asyncio.wait_for(task, timeout=float(hard_sec)), None
            return await task, None
        except asyncio.TimeoutError:
            try:
                task.cancel()
            except Exception as exc:
                biz.warn_once(
                    "⚠️ Cloud115 离线任务取消失败：已忽略（不影响超时兜底返回）。建议：检查后台任务状态/事件循环是否已关闭。",
                    exc=exc,
                )
            return [_outmsg_cls().plain(_fmt(f"❌ 提交离线任务超时（>{int(hard_sec)}s）。可能是网络/DB 锁/115 服务异常；请稍后重试并查看日志。"))], "timeout"

    if wp_path_id_override:
        error_code: Optional[str] = None
        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…"))
            except Exception as e:
                biz.warn_once("⚠️ 编辑离线任务消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…"))
            mid = int(processing or 0)

        try:
            try:
                s = get_settings()
                # hard cap: prefer explicit CLOUD115_OFFLINE_FLOW_TIMEOUT, otherwise use TG 预算上限
                flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 0.0) or 0.0)
                if not flow_timeout or flow_timeout <= 0:
                    flow_timeout = float(getattr(s, "TG_BUDGET_OFFLINE_MAX_SEC", 60.0) or 60.0)
                soft_budget = float(getattr(s, "TG_BUDGET_TOTAL_SEC", 20.0) or 20.0)
            except Exception as e:
                biz.warn_once("⚠️ 获取离线任务超时配置失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                flow_timeout = 60.0
                soft_budget = 20.0

            msgs, error_code = await _await_with_soft_budget(
                _cloud115_feature_module().handle_cloud115_offline(
                    chat_id=chat_id,
                    urls=urls,
                    wp_path_id_override=wp_path_id_override,
                    user_id=user_id,
                ),
                mid=mid,
                soft_sec=soft_budget,
                hard_sec=flow_timeout,
            )
        except asyncio.TimeoutError:
            error_code = "timeout"
            msgs = [_outmsg_cls().plain(_fmt("❌ 提交离线任务超时。可能是 DB 锁/网络问题；请稍后重试或查看日志。"))]
        except Exception as e:
            error_code = "internal_error"
            try:
                reason = str(e).strip() or type(e).__name__
            except Exception as e:
                biz.warn_once("⚠️ 获取异常原因失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                reason = type(e).__name__
            if len(reason) > 180:
                reason = reason[:178] + "…"
            msgs = [_outmsg_cls().plain(_fmt(f"❌ 提交离线任务失败：{reason}"))]

        if not msgs:
            error_code = error_code or "empty_receipt"
            msgs = [_outmsg_cls().plain(_fmt("ℹ️ 已处理（无回执输出）"))]
        result_msgs = list(msgs or [])
        if mid and msgs:
            first, rest = msgs[0], msgs[1:]
            if first.reply_markup:
                await tg_edit_message_kb(chat_id, mid, _fmt(first.text), reply_markup=first.reply_markup)
            else:
                await tg_edit_message(chat_id, mid, _fmt(first.text))
            msgs = rest
        for m in msgs or []:
            await tg_send_message_ret(chat_id, _fmt(m.text), reply_markup=m.reply_markup)
        return _build_submit_contract(
            job_id=job_id,
            error_code=error_code,
            messages=result_msgs,
            processing_message_id=(mid or None),
            terminal=True,
        )

    try:
        ask_each = await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == "ask"
    except Exception as e:
        biz.warn_once("⚠️ 获取离线目录选择模式失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        ask_each = False

    if ask_each and urls:
        # If a directory picker is already open for this user in this chat,
        # append URLs to that same picker instead of creating a new one.
        try:
            it0 = _session_manager().find_active_by_owner("115offdir", chat_id=int(chat_id), user_id=int(user_id))
        except Exception:
            biz.detail(
                "ℹ️ 查找目录选择会话失败：无法检测是否已有目录选择界面。影响：可能会重复弹出目录选择界面",
                exc_info=True,
            )
            it0 = None
        if it0 and int(getattr(it0, "message_id", 0) or 0) > 0:
            biz.ok(
                "✅ 检测到已有目录选择界面：将本次离线链接追加到同一会话",
                本次新增条数=len(urls),
            )
            await _cloud115_feature_module().start_offdir_picker(
                chat_id=chat_id,
                user_id=user_id,
                urls=urls,
                edit_message_id=int(it0.message_id),
            )
            return _build_submit_contract(
                job_id=job_id,
                error_code=None,
                messages=[],
                processing_message_id=int(it0.message_id),
                terminal=False,
            )

        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…"))
            except Exception as e:
                biz.warn_once("⚠️ 编辑加载目录消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…"))
            mid = int(processing or 0)
        await _cloud115_feature_module().start_offdir_picker(
            chat_id=chat_id,
            user_id=user_id,
            urls=urls,
            edit_message_id=(mid or None),
        )
        return _build_submit_contract(
            job_id=job_id,
            error_code=None,
            messages=[],
            processing_message_id=(mid or None),
            terminal=False,
        )

    mid = int(edit_message_id or 0)
    if mid:
        try:
            await tg_edit_message(chat_id, mid, _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…"))
        except Exception as e:
            biz.warn_once("⚠️ 编辑提交任务消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            mid = 0
    if not mid:
        processing = await tg_send_message_ret(chat_id, _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…"))
        mid = int(processing or 0)

    error_code: Optional[str] = None
    try:
        try:
            s = get_settings()
            flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 0.0) or 0.0)
            if not flow_timeout or flow_timeout <= 0:
                flow_timeout = float(getattr(s, "TG_BUDGET_OFFLINE_MAX_SEC", 60.0) or 60.0)
            soft_budget = float(getattr(s, "TG_BUDGET_TOTAL_SEC", 20.0) or 20.0)
        except Exception as e:
            biz.warn_once("⚠️ 获取离线任务超时配置失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            flow_timeout = 60.0
            soft_budget = 20.0

        msgs, error_code = await _await_with_soft_budget(
            _cloud115_feature_module().handle_cloud115_offline(
                chat_id=chat_id,
                urls=urls,
                wp_path_id_override=None,
                user_id=user_id,
            ),
            mid=mid,
            soft_sec=soft_budget,
            hard_sec=flow_timeout,
        )
    except asyncio.TimeoutError:
        error_code = "timeout"
        msgs = [_outmsg_cls().plain(_fmt("❌ 提交离线任务超时。可能是 DB 锁/网络问题；请稍后重试或查看日志。"))]
    except Exception as e:
        error_code = "internal_error"
        try:
            reason = str(e).strip() or type(e).__name__
        except Exception as e:
            biz.warn_once("⚠️ 获取异常原因失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            reason = type(e).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
        msgs = [_outmsg_cls().plain(_fmt(f"❌ 提交离线任务失败：{reason}"))]

    if not msgs:
        error_code = error_code or "empty_receipt"
        msgs = [_outmsg_cls().plain(_fmt("ℹ️ 已处理（无回执输出）"))]

    result_msgs = list(msgs or [])
    if mid and msgs:
        first, rest = msgs[0], msgs[1:]
        if first.reply_markup:
            await tg_edit_message_kb(chat_id, mid, _fmt(first.text), reply_markup=first.reply_markup)
        else:
            await tg_edit_message(chat_id, mid, _fmt(first.text))
        msgs = rest
    for m in msgs or []:
        await tg_send_message_ret(chat_id, _fmt(m.text), reply_markup=m.reply_markup)
    return _build_submit_contract(
        job_id=job_id,
        error_code=error_code,
        messages=result_msgs,
        processing_message_id=(mid or None),
        terminal=True,
    )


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
    await _cloud115_feature_module().handle_cloud115_qrcode_login(chat_id, user_id)
