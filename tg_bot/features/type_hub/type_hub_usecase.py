"""TypeHub disambiguation flow.

When a message contains >=2 actionable types (share/offline/hdhive), we show a
selection card and wait for user choice.

Design goals:
- Default no-op (do nothing unless user clicks)
- HDHive button highlighted (⭐)
- Never show legacy HttpOtherSet summary card in this path
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from core.stage_timer import StageTimer
from core.suppress import safe_hash8, suppress
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_clear_keyboard,
    tg_edit_message_clear_kb,
    tg_send_message_ret,
)
from tg_bot.app.handlers_cloud115 import run_cloud115_offline_submit
from tg_bot.app.handlers_share import prepare_pending_password_assist, run_share_urls
from tg_bot.common.bg_tasks import spawn_bg_task
from tg_bot.common.progress import TgProgressMessage
from tg_bot.common.session_manager import HANDLED_TEXT, SESSION_MANAGER

from ...common.callback_guard import CALLBACK_GUARD
from .type_hub_ui import build_type_hub_keyboard, build_type_hub_text

biz = get_biz_logger(__name__)


def _hdhive_handlers_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.handlers")


async def handle_hdhive_link(*args, **kwargs) -> Any:
    handlers = _hdhive_handlers_module()
    result_handler = getattr(handlers, "handle_hdhive_link_result", None)
    if result_handler is None:
        # Keep hot-reload and older handler modules compatible while the
        # caller normalizes the legacy bool result below.
        result_handler = handlers.handle_hdhive_link
    return await result_handler(*args, **kwargs)


def _hdhive_status_value(value: Any) -> str:
    if value is True:
        return "success"
    if value is False or value is None:
        return "failure"
    return str(getattr(value, "value", value) or "failure")


_SCOPE = "type_hub"
_TTL_SEC = 10 * 60


def _type_hub_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.TYPE_HUB)


def __getattr__(name: str):
    if name == "_PREFIX":
        return _type_hub_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"_PREFIX"})


def _cleanup_sessions() -> None:
    try:
        SESSION_MANAGER.cleanup()
    except Exception as e:
        biz.warn_once("⚠️ 非关键异常已忽略：清理会话失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(e).__name__)


async def send_type_hub_summary(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    share_urls: List[str],
    offline_urls: List[str],
    hdhive_urls: List[str],
    wp_path_id_override: Optional[int] = None,
    tmdb_id: Optional[int] = None,
    season: Optional[int] = None,
    hint_text: Optional[str] = None,
    hint_text_raw: Optional[str] = None,
    prefix_tip: Optional[str] = None,
) -> None:
    """Send selection card and create a short-lived session."""
    _cleanup_sessions()
    tok = uuid.uuid4().hex[:8]

    SESSION_MANAGER.create(
        _SCOPE,
        token=tok,
        chat_id=int(chat_id),
        user_id=int(user_id),
        message_id=0,
        data={
            "chat_type": str(chat_type or "").lower(),
            "share_urls": list(share_urls or []),
            "offline_urls": list(offline_urls or []),
            "hdhive_urls": list(hdhive_urls or []),
            "wp_path_id": int(wp_path_id_override) if wp_path_id_override is not None else None,
            "tmdb_id": int(tmdb_id) if tmdb_id is not None else None,
            "season": int(season) if season is not None else None,
            "hint_text": str(hint_text or "").strip() or None,
            "hint_text_raw": str(hint_text_raw or "").strip() or None,
            "done": False,
        },
        ttl_sec=int(_TTL_SEC),
        sliding=True,
    )

    text = build_type_hub_text(share_n=len(share_urls or []), offline_n=len(offline_urls or []), hdhive_n=len(hdhive_urls or []))
    if isinstance(prefix_tip, str) and prefix_tip.strip():
        text = f"{prefix_tip.strip()}\n\n{text}"
    kb = build_type_hub_keyboard(_type_hub_cb_prefix(), tok)
    mid = await tg_send_message_ret(chat_id, text, reply_markup=kb)
    if mid:
        it = SESSION_MANAGER.get_item(_SCOPE, tok, touch=True)
        if it:
            it.message_id = int(mid)

    biz.ok(
        "📌 已展示类型汇总卡（等待用户选择）",
        stage="type_hub",
        chat_id=chat_id,
        user_id=user_id,
        share_n=len(share_urls or []),
        offline_n=len(offline_urls or []),
        hdhive_n=len(hdhive_urls or []),
    )


async def _run_share_flow(
    *,
    chat_id: int,
    user_id: int,
    share_urls: List[str],
    tmdb_id: Optional[int],
    season: Optional[int],
    hint_text: Optional[str],
    hint_text_raw: Optional[str],
    edit_message_id: Optional[int] = None,
) -> None:
    # Reuse router-level share flow for consistent UX.
    await prepare_pending_password_assist(
        chat_id=chat_id,
        user_id=user_id,
        share_urls=list(share_urls or []),
        hint_text=(hint_text if isinstance(hint_text, str) else None),
        hint_text_raw=(hint_text_raw if isinstance(hint_text_raw, str) else None),
        season=(season if isinstance(season, int) else None),
    )
    await run_share_urls(
        chat_id=chat_id,
        user_id=user_id,
        share_urls=list(share_urls or []),
        tmdb_id=tmdb_id,
        season=season,
        hint_text=(hint_text if isinstance(hint_text, str) else None),
        hint_text_raw=(hint_text_raw if isinstance(hint_text_raw, str) else None),
        edit_message_id=(int(edit_message_id) if edit_message_id is not None else None),
    )


async def _run_offline_flow(
    *,
    chat_id: int,
    user_id: int,
    urls: List[str],
    wp_path_id: Optional[int],
    edit_message_id: Optional[int] = None,
) -> Dict[str, Any]:
    return await run_cloud115_offline_submit(
        chat_id=chat_id,
        user_id=user_id,
        urls=list(urls or []),
        wp_path_id_override=(int(wp_path_id) if wp_path_id is not None else None),
        edit_message_id=(int(edit_message_id) if edit_message_id is not None else None),
    )


def _new_job_id() -> str:
    return uuid.uuid4().hex[:12]


def _quiesce_heartbeat(hb_stop: Any, hb_task: Any) -> None:
    """停止进度卡心跳：在把进度卡交给子流程复用前调用，避免心跳与子流程编辑同一条消息竞态。

    仅设置停止事件并取消心跳任务；finally 块仍会再次设置/取消，重复调用安全。
    """
    try:
        if hb_stop is not None:
            hb_stop.set()
    except Exception as exc:
        suppress(site="type_hub:quiesce_heartbeat_stop", exc=exc, logger=biz, fallback=None)
    try:
        if hb_task is not None:
            hb_task.cancel()
    except Exception as exc:
        suppress(site="type_hub:quiesce_heartbeat_cancel", exc=exc, logger=biz, fallback=None)


async def _run_hdhive_action(
    *,
    pm: TgProgressMessage,
    hb_stop: Any,
    hb_task: Any,
    chat_id: int,
    user_id: int,
    chat_type: str,
    hdhive_urls: List[str],
    job_id: str,
) -> str:
    await pm.step(2, 3, "正在解析 HDHive（可能需要网络请求）")
    # 复用进度卡承载首个结果；交接前停止心跳，避免竞态覆盖。
    _quiesce_heartbeat(hb_stop, hb_task)
    urls = list(hdhive_urls or [])[:8]
    if not urls:
        await pm.done_fail("没有可处理的 HDHive 链接（已记录日志）。请重新发送链接后重试。")
        biz.warn(
            "⚠️ [类型汇总]HDHive 处理列表为空：已拒绝记录为成功完成。",
            stage="type_hub",
            action="hdhive",
            job_id=job_id,
        )
        return "failure"

    first_mid: Optional[int] = int(pm.message_id) if pm.message_id else None
    action_required = False
    failed = False
    for url in urls:
        try:
            handled = await handle_hdhive_link(
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                url=str(url or ""),
                edit_message_id=first_mid,
            )
        except Exception as exc:
            failed = True
            reason = str(exc).strip() or type(exc).__name__
            if len(reason) > 160:
                reason = reason[:158] + "…"
            biz.fail(
                "❌ [类型汇总]HDHive 单链接解析异常：已记录并继续处理其余链接。",
                stage="type_hub",
                action="hdhive",
                job_id=job_id,
                url=str(url or ""),
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            failure_text = f"❌ HDHive 链接解析失败：{reason}（已记录日志）。请稍后重试。"
            try:
                if not first_mid:
                    await tg_send_message_ret(chat_id, failure_text)
            except Exception as notify_exc:
                biz.warn_once(
                    "⚠️ 发送 HDHive 单链接异常提示失败：已记录错误日志，并继续处理其余链接。",
                    exc=notify_exc,
                )
            first_mid = None
            continue
        status = _hdhive_status_value(handled)
        if status == "action_required":
            action_required = True
            biz.info(
                "ℹ️ [类型汇总]HDHive 已转入等待用户操作：恢复按钮已保留，不记录为失败。",
                stage="type_hub",
                action="hdhive",
                job_id=job_id,
                url=str(url or ""),
            )
        elif status != "success":
            failed = True
            biz.warn(
                "⚠️ [类型汇总]HDHive 单链接解析返回失败状态：已保留底层错误提示，不记录为成功完成，无需操作。",
                stage="type_hub",
                action="hdhive",
                job_id=job_id,
                url=str(url or ""),
            )
        first_mid = None
    if failed:
        return "failure"
    if action_required:
        return "action_required"
    return "success"


async def _run_offline_action(
    *,
    pm: TgProgressMessage,
    hb_stop: Any,
    hb_task: Any,
    st: StageTimer,
    chat_id: int,
    user_id: int,
    offline_urls: List[str],
    wp_path_id: Optional[int],
    job_id: str,
    on_anchor_handoff: Any,
) -> None:
    t1 = time.perf_counter()
    await pm.step(2, 3, "正在提交离线任务到 115（会持续更新回执）")
    # 离线子流程会继续编辑这张卡片；交接后外层心跳不能再覆盖目录页或回执。
    _quiesce_heartbeat(hb_stop, hb_task)
    result = await run_cloud115_offline_submit(
        chat_id=chat_id,
        user_id=user_id,
        urls=list(offline_urls or []),
        wp_path_id_override=(int(wp_path_id) if wp_path_id is not None else None),
        edit_message_id=(int(pm.message_id) if pm.message_id else None),
        job_id=str(job_id),
        on_anchor_handoff=on_anchor_handoff,
    )
    st.mark("offline", t1)
    if not bool(result.get("terminal", True)):
        biz.info(
            "ℹ️ [类型汇总]离线提交流程已转入用户后续操作：当前等待目录选择，不追加完成提示。",
            stage="type_hub",
            job_id=job_id,
            terminal=False,
        )
    elif not result.get("error_code"):
        biz.ok(
            "✅ [类型汇总]离线后台任务已完成",
            stage="type_hub",
            action="offline",
            job_id=job_id,
            chat_id=chat_id,
            user_id=user_id,
            error_code=result.get("error_code"),
            terminal=True,
            elapsed_ms=st.total_ms(),
            top_slow_stages=st.top_slow(),
        )
    else:
        biz.warn(
            "⚠️ [类型汇总]离线提交流程返回非空错误码：保留底层回执，不再追加成功提示。",
            stage="type_hub",
            job_id=job_id,
            error_code=result.get("error_code"),
        )


async def _run_action_job(
    *,
    action: str,
    pm: TgProgressMessage,
    chat_id: int,
    user_id: int,
    chat_type: str,
    share_urls: List[str],
    offline_urls: List[str],
    hdhive_urls: List[str],
    wp_path_id: Optional[int],
    tmdb_id: Optional[int],
    season: Optional[int],
    hint_text: Optional[str],
    hint_text_raw: Optional[str],
    job_id: str,
    tok: str,
) -> None:
    """Background job for TypeHub actions.

    Must:
    - keep TG update path fast (callback handler only schedules)
    - keep progress visible (placeholder updated + heartbeat)
    - never swallow exceptions silently
    """

    st = StageTimer()
    hb_task, hb_stop = pm.start_heartbeat(hint="仍在处理中（后台执行中）…")
    action_completed_ok = True
    anchor_handed_off = False

    def _mark_anchor_handed_off(_owner_message_id: int) -> None:
        nonlocal anchor_handed_off
        anchor_handed_off = True

    try:
        await pm.step(1, 3, "已收到选择，开始后台处理", ok=True)

        if action == "hdhive":
            t1 = time.perf_counter()
            anchor_handed_off = True
            hdhive_status = await _run_hdhive_action(
                pm=pm,
                hb_stop=hb_stop,
                hb_task=hb_task,
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                hdhive_urls=hdhive_urls,
                job_id=job_id,
            )
            action_completed_ok = hdhive_status == "success"
            if hdhive_status == "action_required":
                biz.info(
                    "ℹ️ [类型汇总]HDHive 后台任务等待用户操作：不追加完成或失败提示。",
                    stage="type_hub",
                    action=action,
                    job_id=job_id,
                )
            st.mark("hdhive", t1)
            # 结果已落在进度卡（或后续新消息），不再追加冗余的"已结束"收尾提示。

        elif action == "share":
            t1 = time.perf_counter()
            await pm.step(2, 3, "正在处理分享链接（识别/匹配/订阅在后台执行）")
            # 复用进度卡承载分享结果，避免双消息。批量或需要候选选择 UI 时，
            # run_share_urls 内部只对单链接复用该消息、其余自动新发。
            # 交接前静默心跳，防止心跳覆盖子流程写入的结果。
            _quiesce_heartbeat(hb_stop, hb_task)
            anchor_handed_off = True
            await _run_share_flow(
                chat_id=chat_id,
                user_id=user_id,
                share_urls=list(share_urls or []),
                tmdb_id=(int(tmdb_id) if tmdb_id is not None else None),
                season=(int(season) if season is not None else None),
                hint_text=(str(hint_text) if hint_text else None),
                hint_text_raw=(str(hint_text_raw) if hint_text_raw else None),
                edit_message_id=(int(pm.message_id) if pm.message_id else None),
            )
            st.mark("share", t1)
            # 结果已落在进度卡（或候选选择新消息），不再追加冗余的"已结束"收尾提示。

        elif action == "offline":
            await _run_offline_action(
                pm=pm,
                hb_stop=hb_stop,
                hb_task=hb_task,
                st=st,
                chat_id=chat_id,
                user_id=user_id,
                offline_urls=offline_urls,
                wp_path_id=wp_path_id,
                job_id=job_id,
                on_anchor_handoff=_mark_anchor_handed_off,
            )

        else:
            await pm.done_fail("不支持的操作类型（已记录日志）。建议：请重新发送链接并重试。")
            biz.warn(
                "⚠️ [类型汇总]未知操作类型：已拒绝执行。建议：检查 callback_data/action 生成逻辑。",
                stage="type_hub",
                action=action,
                job_id=job_id,
                token_hash=safe_hash8(tok),
            )
            return

        if action != "offline" and action_completed_ok:
            biz.ok(
                "✅ [类型汇总]后台任务已完成",
                stage="type_hub",
                action=action,
                job_id=job_id,
                chat_id=chat_id,
                user_id=user_id,
                elapsed_ms=st.total_ms(),
                top_slow_stages=st.top_slow(),
            )

    except Exception as e:
        biz.fail(
            "❌ [类型汇总]后台任务失败：处理用户选择时发生异常。建议：查看日志字段（job_id/action/token_hash）与 traceback 定位失败点后重试。",
            stage="type_hub",
            action=action,
            job_id=job_id,
            token_hash=safe_hash8(tok),
            chat_id=chat_id,
            user_id=user_id,
            elapsed_ms=st.total_ms(),
            top_slow_stages=st.top_slow(),
            exc_info=True,
        )
        reason = str(e).strip() or type(e).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
        if not anchor_handed_off:
            try:
                await pm.done_fail(f"后台处理失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。")
            except Exception as exc:
                suppress(site="type_hub:progress_done_fail", exc=exc, logger=biz, fallback=None)
    finally:
        hb_stop.set()
        try:
            hb_task.cancel()
        except Exception as exc:
            suppress(site="type_hub:cancel_heartbeat_task", exc=exc, logger=biz, fallback=None)


@dataclass(frozen=True)
class _TypeHubCallbackContext:
    data: str
    cbid: str
    chat_id: int
    user_id: int
    message_id: int
    prefix: str
    parts: list[str]
    action: str
    tok: str


def _type_hub_callback_context(cb: Dict[str, Any]) -> _TypeHubCallbackContext:
    data = str(cb.get("data") or "").strip()
    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    prefix = _type_hub_cb_prefix()
    rest = data[len(prefix) :] if data.startswith(prefix) else ""
    parts = rest.split(":") if data.startswith(prefix) else []

    return _TypeHubCallbackContext(
        data=data,
        cbid=str(cb.get("id") or "").strip(),
        chat_id=int((chat or {}).get("id") or 0),
        user_id=int((frm or {}).get("id") or 0),
        message_id=int((msg or {}).get("message_id") or 0),
        prefix=prefix,
        parts=parts,
        action=parts[0] if parts else "",
        tok=parts[1] if len(parts) >= 2 else "",
    )


async def _ack_type_hub_callback(ctx: _TypeHubCallbackContext) -> None:
    try:
        await tg_answer_callback(ctx.cbid, "已收到，后台处理中…")
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK 失败：已忽略（不影响后台处理）。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:ack:{ctx.chat_id}:{ctx.user_id}:{ctx.tok}",
            exc_info=True,
        )


async def _answer_type_hub_used(ctx: _TypeHubCallbackContext) -> None:
    try:
        await tg_answer_callback(ctx.cbid, "该卡片已使用过，请重新发送链接后再选择")
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK(已使用)失败：已忽略。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:ack_used:{ctx.chat_id}:{ctx.user_id}:{ctx.tok}",
            exc_info=True,
        )


async def _show_type_hub_expired(ctx: _TypeHubCallbackContext) -> None:
    try:
        await tg_answer_callback(ctx.cbid, "会话已过期，请重新发送链接")
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK(过期)失败：已忽略。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:ack_expired:{ctx.chat_id}:{ctx.user_id}:{ctx.tok}",
            exc_info=True,
        )
    try:
        await tg_clear_keyboard(ctx.chat_id, ctx.message_id)
    except Exception:
        biz.warn_once(
            "⚠️ 清除过期键盘失败：已忽略。建议：检查消息是否已删除/权限是否不足。",
            key=f"type_hub:clear_kb_expired:{ctx.chat_id}:{ctx.message_id}",
            exc_info=True,
        )
    try:
        await tg_edit_message_clear_kb(ctx.chat_id, ctx.message_id, "⏳ 会话已过期，请重新发送链接")
    except Exception:
        biz.warn_once(
            "⚠️ 更新过期提示失败：已忽略。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:edit_expired:{ctx.chat_id}:{ctx.message_id}",
            exc_info=True,
        )


async def _load_type_hub_session(ctx: _TypeHubCallbackContext):
    if not ctx.tok:
        return None

    item = SESSION_MANAGER.get_item(_SCOPE, ctx.tok, touch=True)
    if not item:
        if SESSION_MANAGER.was_handled(_SCOPE, ctx.tok):
            # 取消后会话已删：晚到的点击不把「❌ 已取消」改成「会话已过期」
            await _answer_type_hub_quietly(ctx, HANDLED_TEXT, False, event="handled")
            return None
        await _show_type_hub_expired(ctx)
        return None

    if int(item.chat_id or 0) == int(ctx.chat_id or 0) and int(item.user_id or 0) == int(ctx.user_id or 0):
        return item

    # 别人点的：只弹窗提示，不碰卡片（以前改成「❌ 无权限」并清掉按钮，发起人就没法再选了）
    await _answer_type_hub_quietly(ctx, "无权限：该按钮只允许原发送者操作", True, event="forbid")
    return None


async def _answer_type_hub_quietly(ctx: _TypeHubCallbackContext, text: str, show_alert: bool, *, event: str) -> None:
    try:
        await tg_answer_callback(ctx.cbid, text, show_alert)
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK 失败：已忽略，卡片保持原样。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:ack_{event}:{ctx.chat_id}:{ctx.user_id}:{ctx.tok}",
            exc_info=True,
        )


async def _handle_type_hub_close(ctx: _TypeHubCallbackContext) -> bool:
    if ctx.action != "close":
        return False

    # M3: close 用明确的"已取消"应答，而非误导性的"后台处理中"。
    try:
        await tg_answer_callback(ctx.cbid, "已取消")
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK(已取消)失败：已忽略。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:ack_close:{ctx.chat_id}:{ctx.user_id}:{ctx.tok}",
            exc_info=True,
        )
    SESSION_MANAGER.pop(_SCOPE, ctx.tok)
    try:
        await tg_edit_message_clear_kb(ctx.chat_id, ctx.message_id, "❌ 已取消")
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            stage="type_hub",
            exc_info=True,
        )
    return True


def _type_hub_job_payload(meta: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "share_urls": list(meta.get("share_urls") or []),
        "offline_urls": list(meta.get("offline_urls") or []),
        "hdhive_urls": list(meta.get("hdhive_urls") or []),
        "wp_path_id": meta.get("wp_path_id"),
        "tmdb_id": meta.get("tmdb_id"),
        "season": meta.get("season"),
        "hint_text": meta.get("hint_text"),
        "hint_text_raw": meta.get("hint_text_raw"),
        "chat_type": str(meta.get("chat_type") or "").lower() or "private",
    }


def _log_type_hub_choice(ctx: _TypeHubCallbackContext, payload: Dict[str, Any]) -> None:
    biz.info(
        "ℹ️ 用户在类型汇总卡中做出选择",
        stage="type_hub",
        action=ctx.action,
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        share_n=len(payload["share_urls"]),
        offline_n=len(payload["offline_urls"]),
        hdhive_n=len(payload["hdhive_urls"]),
    )


async def _create_type_hub_progress(ctx: _TypeHubCallbackContext, job_id: str) -> TgProgressMessage:
    return await TgProgressMessage.ensure(
        chat_id=ctx.chat_id,
        message_id=ctx.message_id,
        job_id=job_id,
        title="⏳ 处理中",
        initial="已收到你的选择：已进入后台队列，稍后会更新结果。",
    )


async def _spawn_type_hub_action_job(ctx: _TypeHubCallbackContext, payload: Dict[str, Any]) -> None:
    jid = _new_job_id()
    pm = await _create_type_hub_progress(ctx, jid)
    job_coro = _run_action_job(
        action=ctx.action,
        pm=pm,
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        chat_type=payload["chat_type"],
        share_urls=payload["share_urls"],
        offline_urls=payload["offline_urls"],
        hdhive_urls=payload["hdhive_urls"],
        wp_path_id=(int(payload["wp_path_id"]) if payload["wp_path_id"] is not None else None),
        tmdb_id=(int(payload["tmdb_id"]) if payload["tmdb_id"] is not None else None),
        season=(int(payload["season"]) if payload["season"] is not None else None),
        hint_text=(str(payload["hint_text"]) if payload["hint_text"] else None),
        hint_text_raw=(str(payload["hint_text_raw"]) if payload["hint_text_raw"] else None),
        job_id=jid,
        tok=ctx.tok,
    )
    try:
        await spawn_bg_task(
            job_coro,
            name=f"type_hub:{ctx.action}:{jid}",
            domain="TG类型汇总",
            action=str(ctx.action),
            job_id=jid,
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
        )
    except Exception:
        job_coro.close()
        raise


async def _guard_and_spawn_type_hub_action(ctx: _TypeHubCallbackContext, meta: Dict[str, Any]) -> None:
    guard_key = f"{_SCOPE}:{ctx.tok}:{ctx.chat_id}:{ctx.user_id}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=30.0) as ok:
        if not ok:
            return

        meta["done"] = True
        payload = _type_hub_job_payload(meta)
        _log_type_hub_choice(ctx, payload)
        try:
            await _spawn_type_hub_action_job(ctx, payload)
        except Exception:
            meta["done"] = False
            raise


async def process_type_hub_callback(cb: Dict[str, Any]) -> None:
    """Handle callbacks whose data starts with TYPE_HUB prefix."""
    ctx = _type_hub_callback_context(cb)
    if not ctx.data.startswith(ctx.prefix):
        await tg_answer_callback(ctx.cbid, "已忽略")
        return

    # M3: 先判会话状态，再决定 ACK，避免"处理中"与"已过期/已使用"自相矛盾。
    # 权衡：合法首次点击的"处理中"ACK 因此延后到会话读取之后。当前 SESSION_MANAGER
    # 为进程内内存操作，延迟可忽略；若日后 session 后端改为远程存储，这里会退化为
    # "按钮转圈到读取完成"，届时应把即时 ACK 拆回到状态判定之前。
    item = await _load_type_hub_session(ctx)
    if not item:
        # 过期/无权限已在 _load_type_hub_session 内 answer + 更新卡片。
        return

    meta = item.data
    if bool(meta.get("done")) and ctx.action != "close":
        await _answer_type_hub_used(ctx)
        return
    if await _handle_type_hub_close(ctx):
        return

    # 合法且首次操作：此时才 ACK"处理中"并入队。
    await _ack_type_hub_callback(ctx)
    await _guard_and_spawn_type_hub_action(ctx, meta)
