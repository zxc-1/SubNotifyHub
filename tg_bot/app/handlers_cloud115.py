from __future__ import annotations

import asyncio
import importlib
from collections.abc import Awaitable, Callable
from typing import Any, Dict, List, Optional, TypeVar, cast

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_delete_message, tg_edit_message, tg_edit_message_kb, tg_send_message_ret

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


def _fmt(text: str) -> str:
    # Keep user messages clean. Correlation IDs live in logs.
    return str(text or "")


def _notify_anchor_handoff(on_anchor_handoff: Callable[[int], None] | None, message_id: int) -> None:
    mid = int(message_id or 0)
    if on_anchor_handoff is None or not mid:
        return
    try:
        on_anchor_handoff(mid)
    except Exception as exc:
        biz.warn_once(
            "⚠️ 通知上层离线消息已交接失败：已忽略，不影响底层回执渲染。",
            key=f"cloud115:anchor_handoff:{mid}",
            message_id=mid,
            exc=exc,
        )


async def _await_with_soft_budget(
    coro: Awaitable[T], *, mid: int, chat_id: int, job_id: Optional[str], soft_sec: float, hard_sec: float
) -> tuple[T, None] | tuple[list[Any], str]:
    """Run offline submit with a soft UX budget and a hard safety cap."""
    task = asyncio.create_task(coro, name=f"cloud115_offline:{mid or chat_id}:{job_id or ''}")
    loop = asyncio.get_running_loop()
    started_at = loop.time()
    if soft_sec and soft_sec > 0:
        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout=float(soft_sec)), None
        except asyncio.TimeoutError:
            await _edit_soft_budget_notice(chat_id=chat_id, mid=mid, soft_sec=soft_sec)
    try:
        if hard_sec and hard_sec > 0:
            remaining = max(0.0, float(hard_sec) - max(0.0, loop.time() - started_at))
            return await asyncio.wait_for(task, timeout=remaining), None
        return await task, None
    except asyncio.TimeoutError:
        await _cancel_timeout_task(task)
        return [_outmsg_cls().plain(_fmt(f"❌ 提交离线任务超时（>{int(hard_sec)}s）。可能是网络/DB 锁/115 服务异常；请稍后重试并查看日志。"))], "timeout"


async def _edit_soft_budget_notice(*, chat_id: int, mid: int, soft_sec: float) -> None:
    if not mid:
        return
    try:
        await tg_edit_message(
            chat_id, mid, _fmt(f"📥 ⏳ 已运行 {int(soft_sec)}s 仍未完成，将继续在后台提交…\n你可以先去做别的，完成后我会在本条消息更新结果。")
        )
    except Exception:
        biz.warn_once(
            "⚠️ 更新离线提交超时提示失败：已忽略（不影响主流程）。建议检查 TG 出站/消息是否被删除。",
            key=f"cloud115_offline:soft_budget:{chat_id}:{mid}",
            exc_info=True,
        )


async def _cancel_timeout_task(task: asyncio.Task[Any]) -> None:
    try:
        task.cancel()
    except Exception as exc:
        biz.warn_once(
            "⚠️ Cloud115 离线任务取消失败：已忽略（不影响超时兜底返回）。建议：检查后台任务状态/事件循环是否已关闭。",
            exc=exc,
        )


def _offline_flow_budgets() -> tuple[float, float]:
    try:
        settings = get_settings()
        flow_timeout = float(getattr(settings, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 0.0) or 0.0)
        if not flow_timeout or flow_timeout <= 0:
            flow_timeout = float(getattr(settings, "TG_BUDGET_OFFLINE_MAX_SEC", 60.0) or 60.0)
        return flow_timeout, float(getattr(settings, "TG_BUDGET_TOTAL_SEC", 20.0) or 20.0)
    except Exception as exc:
        biz.warn_once("⚠️ 获取离线任务超时配置失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
        return 60.0, 20.0


async def _prepare_processing_message(*, chat_id: int, urls: list[str], edit_message_id: Optional[int], action: str, warn_message: str) -> int:
    text = _fmt(f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在{action}…")
    mid = int(edit_message_id or 0)
    if mid:
        try:
            await tg_edit_message(chat_id, mid, text)
            return mid
        except Exception as exc:
            biz.warn_once(warn_message, exc=exc)
    processing = await tg_send_message_ret(chat_id, text)
    return int(processing or 0)


def _exception_message(exc: BaseException) -> str:
    try:
        reason = str(exc).strip() or type(exc).__name__
    except Exception as reason_exc:
        biz.warn_once("⚠️ 获取异常原因失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=reason_exc)
        reason = type(exc).__name__
    return reason[:178] + "…" if len(reason) > 180 else reason


async def _run_offline_submit_core(
    *, chat_id: int, user_id: int, urls: list[str], wp_path_id_override: Optional[int], mid: int, job_id: Optional[str]
) -> tuple[list[Any], Optional[str]]:
    flow_timeout, soft_budget = _offline_flow_budgets()
    try:
        result, budget_error = await _await_with_soft_budget(
            _call_cloud115_offline_result(
                chat_id=chat_id,
                user_id=user_id,
                urls=urls,
                wp_path_id_override=wp_path_id_override,
            ),
            mid=mid,
            chat_id=chat_id,
            job_id=job_id,
            soft_sec=soft_budget,
            hard_sec=flow_timeout,
        )
        if budget_error is not None:
            return cast(list[Any], result), budget_error
        return cast(tuple[list[Any], Optional[str]], result)
    except asyncio.TimeoutError:
        return [_outmsg_cls().plain(_fmt("❌ 提交离线任务超时。可能是 DB 锁/网络问题；请稍后重试或查看日志。"))], "timeout"
    except Exception as exc:
        return [_outmsg_cls().plain(_fmt(f"❌ 提交离线任务失败：{_exception_message(exc)}"))], "internal_error"


async def _call_cloud115_offline_result(
    *,
    chat_id: int,
    user_id: int,
    urls: list[str],
    wp_path_id_override: Optional[int],
) -> tuple[list[Any], Optional[str]]:
    feature = _cloud115_feature_module()
    result_handler = getattr(feature, "handle_cloud115_offline_result", None)
    if callable(result_handler):
        async_result_handler = cast(Callable[..., Awaitable[Any]], result_handler)
        result = await async_result_handler(
            chat_id=chat_id,
            urls=urls,
            wp_path_id_override=wp_path_id_override,
            user_id=user_id,
        )
        return list(getattr(result, "messages", []) or []), getattr(result, "error_code", None)
    messages = await feature.handle_cloud115_offline(
        chat_id=chat_id,
        urls=urls,
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )
    return list(messages or []), None


def _ensure_receipt_messages(messages: list[Any], error_code: Optional[str]) -> tuple[list[Any], Optional[str]]:
    if messages:
        return messages, error_code
    return [_outmsg_cls().plain(_fmt("ℹ️ 已处理（无回执输出）"))], error_code or "empty_receipt"


async def _render_first_receipt(*, chat_id: int, mid: int, first: Any) -> Optional[int]:
    """把首条回执写到处理中的那条消息上，返回回执所在的消息 ID；没显示出来返回 None。

    编辑结果说不准（返回 None：5xx、限流、没有响应）时任务其实已经提交了：改发一条内容相同的新回执、删掉原来那条，
    不能让上层把锚点改成「后台提交失败」，用户照提示重试会再提交一次。
    """
    if first.reply_markup:
        edit_ok = await tg_edit_message_kb(chat_id, mid, _fmt(first.text), reply_markup=first.reply_markup)
    else:
        edit_ok = await tg_edit_message(chat_id, mid, _fmt(first.text))
    if edit_ok is True:
        return mid
    if edit_ok is not None:
        return None
    return await _resend_first_receipt(chat_id=chat_id, mid=mid, first=first)


async def _resend_first_receipt(*, chat_id: int, mid: int, first: Any) -> Optional[int]:
    if first.reply_markup:
        sent_mid = await tg_send_message_ret(chat_id, _fmt(first.text), reply_markup=first.reply_markup)
    else:
        sent_mid = await tg_send_message_ret(chat_id, _fmt(first.text))
    if not sent_mid:
        return None
    biz.warn_once(
        "⚠️ 离线回执编辑结果不明：已改发一条新回执，接着删掉原来那条消息（它可能已经改成回执，也可能还停在「正在提交…」）。无需操作。",
        key=f"cloud115:receipt_resent:{chat_id}:{mid}",
        chat_id=int(chat_id),
        message_id=int(mid),
        new_message_id=int(sent_mid),
    )
    # 新回执发出去了才删旧的：旧的不管改没改成，留着都是多余的一条（停在「正在提交…」会让人以为没提交又发一次）
    if int(sent_mid) != int(mid):
        await _delete_replaced_receipt_anchor(chat_id=chat_id, mid=mid, new_mid=int(sent_mid))
    return int(sent_mid)


async def _delete_replaced_receipt_anchor(*, chat_id: int, mid: int, new_mid: int) -> None:
    try:
        await tg_delete_message(int(chat_id), int(mid))
    except Exception:
        biz.warn_once(
            "⚠️ 改发离线回执后删除原消息失败：聊天里会多一条旧消息，以新发的那条回执为准；不影响已经提交的任务，不要重复提交。",
            key=f"cloud115:receipt_resent_delete_failed:{chat_id}:{mid}",
            chat_id=int(chat_id),
            message_id=int(mid),
            new_message_id=int(new_mid),
            exc_info=True,
        )


async def _deliver_submit_messages(*, chat_id: int, mid: int, messages: list[Any], on_anchor_handoff: Callable[[int], None] | None) -> list[Any]:
    result_messages = list(messages or [])
    pending = list(messages or [])
    handoff_reported = False
    if mid and pending:
        first, pending = pending[0], pending[1:]
        owner_mid = await _render_first_receipt(chat_id=chat_id, mid=mid, first=first)
        if owner_mid:
            _notify_anchor_handoff(on_anchor_handoff, owner_mid)
            handoff_reported = True
        elif on_anchor_handoff is not None:
            raise RuntimeError("离线首条回执未确认渲染成功")
    for message in pending:
        sent_mid = await tg_send_message_ret(chat_id, _fmt(message.text), reply_markup=message.reply_markup)
        if not handoff_reported and sent_mid:
            _notify_anchor_handoff(on_anchor_handoff, int(sent_mid))
            handoff_reported = True
    return result_messages


async def _submit_to_resolved_path(
    *,
    chat_id: int,
    user_id: int,
    urls: list[str],
    wp_path_id_override: int,
    edit_message_id: Optional[int],
    job_id: Optional[str],
    on_anchor_handoff: Callable[[int], None] | None,
) -> Dict[str, Any]:
    mid = await _prepare_processing_message(
        chat_id=chat_id,
        urls=urls,
        edit_message_id=edit_message_id,
        action="提交到 115",
        warn_message="⚠️ 编辑离线任务消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
    )
    messages, error_code = await _run_offline_submit_core(
        chat_id=chat_id, user_id=user_id, urls=urls, wp_path_id_override=wp_path_id_override, mid=mid, job_id=job_id
    )
    messages, error_code = _ensure_receipt_messages(list(messages or []), error_code)
    result_messages = await _deliver_submit_messages(
        chat_id=chat_id,
        mid=mid,
        messages=messages,
        on_anchor_handoff=on_anchor_handoff,
    )
    return _build_submit_contract(job_id=job_id, error_code=error_code, messages=result_messages, processing_message_id=(mid or None), terminal=True)


async def _should_ask_each(user_id: int) -> bool | None:
    try:
        return await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == "ask"
    except Exception as exc:
        biz.warn_once("⚠️ 获取离线目录选择模式失败：本次未提交到 115。建议：检查数据库状态后重试。", exc=exc)
        return None


def _active_picker_message_id(*, chat_id: int, user_id: int) -> int | None:
    try:
        item = _session_manager().find_active_by_owner("115offdir", chat_id=int(chat_id), user_id=int(user_id))
    except Exception as exc:
        biz.warn_once(
            "⚠️ 查找目录选择会话失败：无法检测是否已有目录选择界面。"
            "影响：可能会重复弹出目录选择界面。"
            "建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            key=f"cloud115:active_picker:{chat_id}:{user_id}",
            exc=exc,
        )
        return None
    mid = int(getattr(item, "message_id", 0) or 0) if item else 0
    return mid or None


async def _delete_superseded_processing_message(*, chat_id: int, edit_message_id: Optional[int], owner_message_id: int) -> None:
    stale_mid = int(edit_message_id or 0)
    if not stale_mid or stale_mid == int(owner_message_id):
        return
    try:
        await tg_delete_message(int(chat_id), stale_mid)
        return
    except Exception:
        biz.warn_once(
            "⚠️ 清理多余离线进度消息失败：已有目录选择卡仍会继续接收链接，不影响提交。",
            key=f"cloud115:superseded_processing:{chat_id}:{stale_mid}",
            chat_id=int(chat_id),
            message_id=stale_mid,
            owner_message_id=int(owner_message_id),
            exc_info=True,
        )
    try:
        await tg_edit_message(
            int(chat_id),
            stale_mid,
            "📥 本次离线链接已合并到已有目录选择消息，请在那条消息继续操作。",
        )
    except Exception:
        biz.warn_once(
            "⚠️ 更新已被取代的离线进度消息失败：已忽略，不影响已有目录选择会话。",
            key=f"cloud115:mark_superseded_processing:{chat_id}:{stale_mid}",
            chat_id=int(chat_id),
            message_id=stale_mid,
            owner_message_id=int(owner_message_id),
            exc_info=True,
        )


async def _append_to_active_picker(
    *,
    chat_id: int,
    user_id: int,
    urls: list[str],
    edit_message_id: Optional[int],
    job_id: Optional[str],
    on_anchor_handoff: Callable[[int], None] | None,
) -> Dict[str, Any] | None:
    mid = _active_picker_message_id(chat_id=chat_id, user_id=user_id)
    if not mid:
        return None
    biz.ok("✅ 检测到已有目录选择界面：将本次离线链接追加到同一会话", 本次新增条数=len(urls))
    rendered_mid = await _cloud115_feature_module().start_offdir_picker(chat_id=chat_id, user_id=user_id, urls=urls, edit_message_id=mid)
    if on_anchor_handoff is not None and int(rendered_mid or 0) != mid:
        raise RuntimeError("目录选择消息未确认渲染成功")
    _notify_anchor_handoff(on_anchor_handoff, mid)
    await _delete_superseded_processing_message(chat_id=chat_id, edit_message_id=edit_message_id, owner_message_id=mid)
    return _build_submit_contract(job_id=job_id, error_code=None, messages=[], processing_message_id=mid, terminal=False)


async def _start_directory_picker(
    *,
    chat_id: int,
    user_id: int,
    urls: list[str],
    edit_message_id: Optional[int],
    job_id: Optional[str],
    on_anchor_handoff: Callable[[int], None] | None,
) -> Dict[str, Any]:
    existing = await _append_to_active_picker(
        chat_id=chat_id,
        user_id=user_id,
        urls=urls,
        edit_message_id=edit_message_id,
        job_id=job_id,
        on_anchor_handoff=on_anchor_handoff,
    )
    if existing is not None:
        return existing
    mid = await _prepare_processing_message(
        chat_id=chat_id,
        urls=urls,
        edit_message_id=edit_message_id,
        action="加载目录",
        warn_message="⚠️ 编辑加载目录消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
    )
    rendered_mid = await _cloud115_feature_module().start_offdir_picker(
        chat_id=chat_id,
        user_id=user_id,
        urls=urls,
        edit_message_id=(mid or None),
    )
    if on_anchor_handoff is not None and int(rendered_mid or 0) != int(mid or 0):
        raise RuntimeError("目录选择消息未确认渲染成功")
    _notify_anchor_handoff(on_anchor_handoff, mid)
    return _build_submit_contract(job_id=job_id, error_code=None, messages=[], processing_message_id=(mid or None), terminal=False)


async def _submit_without_path_picker(
    *,
    chat_id: int,
    user_id: int,
    urls: list[str],
    edit_message_id: Optional[int],
    job_id: Optional[str],
    on_anchor_handoff: Callable[[int], None] | None,
) -> Dict[str, Any]:
    mid = await _prepare_processing_message(
        chat_id=chat_id,
        urls=urls,
        edit_message_id=edit_message_id,
        action="提交到 115",
        warn_message="⚠️ 编辑提交任务消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
    )
    messages, error_code = await _run_offline_submit_core(chat_id=chat_id, user_id=user_id, urls=urls, wp_path_id_override=None, mid=mid, job_id=job_id)
    messages, error_code = _ensure_receipt_messages(list(messages or []), error_code)
    result_messages = await _deliver_submit_messages(
        chat_id=chat_id,
        mid=mid,
        messages=messages,
        on_anchor_handoff=on_anchor_handoff,
    )
    return _build_submit_contract(job_id=job_id, error_code=error_code, messages=result_messages, processing_message_id=(mid or None), terminal=True)


async def run_cloud115_offline_submit(
    *,
    chat_id: int,
    user_id: int,
    urls: List[str],
    wp_path_id_override: Optional[int],
    edit_message_id: Optional[int] = None,
    job_id: Optional[str] = None,
    on_anchor_handoff: Callable[[int], None] | None = None,
) -> Dict[str, Any]:
    """Submit offline urls to 115, preserving v14 behavior (dir pick / edit processing)."""
    urls = list(urls or [])
    if not urls:
        return _build_submit_contract(job_id=job_id, error_code="empty_receipt", messages=[], processing_message_id=None, terminal=True)
    if wp_path_id_override:
        return await _submit_to_resolved_path(
            chat_id=chat_id,
            user_id=user_id,
            urls=urls,
            wp_path_id_override=int(wp_path_id_override),
            edit_message_id=edit_message_id,
            job_id=job_id,
            on_anchor_handoff=on_anchor_handoff,
        )
    ask_each = await _should_ask_each(user_id)
    if ask_each is None:
        messages = [_outmsg_cls().plain("❌ 无法读取离线目录设置，本次未提交到 115。请稍后重试；如持续失败，请联系管理员检查数据库。")]
        delivered = await _deliver_submit_messages(
            chat_id=chat_id,
            mid=int(edit_message_id or 0),
            messages=messages,
            on_anchor_handoff=on_anchor_handoff,
        )
        return _build_submit_contract(
            job_id=job_id,
            error_code="directory_mode_unavailable",
            messages=delivered,
            processing_message_id=edit_message_id,
            terminal=True,
        )
    if ask_each:
        return await _start_directory_picker(
            chat_id=chat_id,
            user_id=user_id,
            urls=urls,
            edit_message_id=edit_message_id,
            job_id=job_id,
            on_anchor_handoff=on_anchor_handoff,
        )
    return await _submit_without_path_picker(
        chat_id=chat_id,
        user_id=user_id,
        urls=urls,
        edit_message_id=edit_message_id,
        job_id=job_id,
        on_anchor_handoff=on_anchor_handoff,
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
