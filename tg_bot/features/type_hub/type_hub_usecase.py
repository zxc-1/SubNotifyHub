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
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from core.stage_timer import StageTimer
from core.suppress import suppress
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
from tg_bot.common.session_manager import SESSION_MANAGER

from ...common.callback_guard import CALLBACK_GUARD
from .type_hub_ui import build_type_hub_keyboard, build_type_hub_text

biz = get_biz_logger(__name__)


def _hdhive_handlers_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.handlers")


async def handle_hdhive_link(*args, **kwargs):
    return await _hdhive_handlers_module().handle_hdhive_link(*args, **kwargs)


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
    try:
        await pm.step(1, 3, "已收到选择，开始后台处理", ok=True)

        if action == "hdhive":
            t1 = time.perf_counter()
            await pm.step(2, 3, "正在解析 HDHive（可能需要网络请求）")
            # Prefer sending new messages for HDHive results to keep the progress card clean.
            for u in list(hdhive_urls or [])[:8]:
                await handle_hdhive_link(
                    chat_id=chat_id,
                    user_id=user_id,
                    chat_type=chat_type,
                    url=str(u or ""),
                    edit_message_id=None,
                )
            st.mark("hdhive", t1)
            await pm.done_ok("Hdhive 解析已结束：结果已通过聊天消息发送（如有 115 链接会继续进入分享识别）。")

        elif action == "share":
            t1 = time.perf_counter()
            await pm.step(2, 3, "正在处理分享链接（识别/匹配/订阅在后台执行）")
            # For consistent UX, do not reuse the progress message as the share session message.
            # The share flow may need to show pick UIs; keep it in separate messages.
            await _run_share_flow(
                chat_id=chat_id,
                user_id=user_id,
                share_urls=list(share_urls or []),
                tmdb_id=(int(tmdb_id) if tmdb_id is not None else None),
                season=(int(season) if season is not None else None),
                hint_text=(str(hint_text) if hint_text else None),
                hint_text_raw=(str(hint_text_raw) if hint_text_raw else None),
                edit_message_id=None,
            )
            st.mark("share", t1)
            await pm.done_ok("分享处理已结束：结果已通过聊天消息发送（如需选择候选，请在新消息中操作）。")

        elif action == "offline":
            t1 = time.perf_counter()
            await pm.step(2, 3, "正在提交离线任务到 115（会持续更新回执）")
            result = await run_cloud115_offline_submit(
                chat_id=chat_id,
                user_id=user_id,
                urls=list(offline_urls or []),
                wp_path_id_override=(int(wp_path_id) if wp_path_id is not None else None),
                edit_message_id=(int(pm.message_id) if pm.message_id else None),
                job_id=str(job_id),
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
                await pm.done_ok("离线提交流程已结束（如上方显示了提交回执，则以回执为准）。")
                biz.ok(
                    "✅ [类型汇总]离线后台任务已完成",
                    stage="type_hub",
                    action=action,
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

        else:
            await pm.done_fail("不支持的操作类型（已记录日志）。建议：请重新发送链接并重试。")
            biz.warn(
                "⚠️ [类型汇总]未知操作类型：已拒绝执行。建议：检查 callback_data/action 生成逻辑。",
                stage="type_hub",
                action=action,
                job_id=job_id,
                token=tok,
            )
            return

        if action != "offline":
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
            "❌ [类型汇总]后台任务失败：处理用户选择时发生异常。建议：查看日志字段（job_id/action/token）与 traceback 定位失败点后重试。",
            stage="type_hub",
            action=action,
            job_id=job_id,
            token=tok,
            chat_id=chat_id,
            user_id=user_id,
            elapsed_ms=st.total_ms(),
            top_slow_stages=st.top_slow(),
            exc_info=True,
        )
        reason = str(e).strip() or type(e).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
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


async def process_type_hub_callback(cb: Dict[str, Any]) -> None:
    """Handle callbacks whose data starts with TYPE_HUB prefix."""
    data = str(cb.get("data") or "").strip()
    cbid = str(cb.get("id") or "").strip()

    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    chat_id = int((chat or {}).get("id") or 0)
    user_id = int((frm or {}).get("id") or 0)
    message_id = int((msg or {}).get("message_id") or 0)
    prefix = _type_hub_cb_prefix()

    if not data.startswith(prefix):
        await tg_answer_callback(cbid, "已忽略")
        return

    try:
        rest = data[len(prefix) :]
        parts = rest.split(":")
        action = parts[0]
        tok = parts[1] if len(parts) >= 2 else ""
    except Exception as e:
        biz.warn(
            "⚠️ 类型汇总回调参数解析失败：无法解析 callback_data。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：回调数据格式异常或被截断。"
            "影响：本次点击无效，请重新发送链接",
            stage="type_hub",
            reason=type(e).__name__,
        )
        await tg_answer_callback(cbid, "参数错误")
        return

    # ACK ASAP (Plan-1/2): stop TG spinner within 500ms.
    try:
        await tg_answer_callback(cbid, "已收到，后台处理中…")
    except Exception:
        # Don't block the flow; log and continue.
        biz.warn_once(
            "⚠️ 回调 ACK 失败：已忽略（不影响后台处理）。建议：检查 Telegram API/网络连通性。",
            key=f"type_hub:ack:{chat_id}:{user_id}:{tok}",
            exc_info=True,
        )

    # Validate session (avoid double answerCallbackQuery).
    if not tok:
        return
    it = SESSION_MANAGER.get_item(_SCOPE, tok, touch=True)
    if not it:
        try:
            await tg_clear_keyboard(chat_id, message_id)
        except Exception:
            biz.warn_once(
                "⚠️ 清除过期键盘失败：已忽略。建议：检查消息是否已删除/权限是否不足。",
                key=f"type_hub:clear_kb_expired:{chat_id}:{message_id}",
                exc_info=True,
            )
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, "⏳ 会话已过期，请重新发送链接")
        except Exception:
            biz.warn_once(
                "⚠️ 更新过期提示失败：已忽略。建议：检查 Telegram API/网络连通性。",
                key=f"type_hub:edit_expired:{chat_id}:{message_id}",
                exc_info=True,
            )
        return
    if int(it.chat_id or 0) != int(chat_id or 0) or int(it.user_id or 0) != int(user_id or 0):
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, "❌ 无权限：该按钮只允许原发送者操作")
        except Exception:
            biz.warn_once(
                "⚠️ 更新无权限提示失败：已忽略。建议：检查 Telegram API/网络连通性。",
                key=f"type_hub:edit_forbid:{chat_id}:{message_id}",
                exc_info=True,
            )
        return

    meta = it.data

    # Idempotency guard: avoid double-click causing double processing.
    if bool(meta.get("done")) and action not in ("close",):
        # Already acked above.
        return

    # Close
    if action in ("close",):
        SESSION_MANAGER.pop(_SCOPE, tok)
        # Already acked.
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, "❌ 已取消")
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", stage="type_hub", exc_info=True
            )
        return

    # Single-flight per session token (avoid double-click double submits)
    guard_key = f"{_SCOPE}:{tok}:{chat_id}:{user_id}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=30.0) as ok:
        if not ok:
            # Already acked.
            return

        meta["done"] = True

        share_urls = list(meta.get("share_urls") or [])
        offline_urls = list(meta.get("offline_urls") or [])
        hdhive_urls = list(meta.get("hdhive_urls") or [])
        wp_path_id = meta.get("wp_path_id")
        tmdb_id = meta.get("tmdb_id")
        season = meta.get("season")
        hint_text = meta.get("hint_text")
        hint_text_raw = meta.get("hint_text_raw")
        chat_type = str(meta.get("chat_type") or "").lower() or "private"

        biz.info(
            "ℹ️ 用户在类型汇总卡中做出选择",
            stage="type_hub",
            action=action,
            chat_id=chat_id,
            user_id=user_id,
            share_n=len(share_urls),
            offline_n=len(offline_urls),
            hdhive_n=len(hdhive_urls),
        )

        # Convert the selection card into a progress placeholder (with job_id).
        jid = _new_job_id()
        pm = await TgProgressMessage.ensure(
            chat_id=chat_id,
            message_id=message_id,
            job_id=jid,
            title="⏳ 处理中",
            initial="已收到你的选择：已进入后台队列，稍后会更新结果。",
        )

        # Schedule heavy work into background (Plan-1).
        await spawn_bg_task(
            _run_action_job(
                action=action,
                pm=pm,
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                share_urls=share_urls,
                offline_urls=offline_urls,
                hdhive_urls=hdhive_urls,
                wp_path_id=(int(wp_path_id) if wp_path_id is not None else None),
                tmdb_id=(int(tmdb_id) if tmdb_id is not None else None),
                season=(int(season) if season is not None else None),
                hint_text=(str(hint_text) if hint_text else None),
                hint_text_raw=(str(hint_text_raw) if hint_text_raw else None),
                job_id=jid,
                tok=tok,
            ),
            name=f"type_hub:{action}:{jid}",
            domain="TG类型汇总",
            action=str(action),
            job_id=jid,
            chat_id=chat_id,
            user_id=user_id,
        )
        return
