"""HttpOtherSet (H) review / offline-preview flow.

v15 behavior:
- H is for remaining http(s) links that are NOT:
  - 115 share links (115.com/s/... or 115cdn.com/s/...)
  - telegra.ph entries
  - offline protocols (magnet/ed2k/thunder/qqdl/flashget/ftp)
- H never auto-submits. It only shows a summary card and a preview UI.

This module follows the v14 tg_bot style:
- inline keyboards
- short-lived in-memory sessions keyed by token
- callbacks routed by a dedicated prefix
"""

from __future__ import annotations

import asyncio
import uuid
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional, Set

from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from ports.settings_provider import get_settings
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_clear_keyboard,
    tg_edit_message_clear_kb,
    tg_edit_message_kb,
    tg_send_message,
    tg_send_message_ret,
)
from tg_bot.common.session_manager import SESSION_MANAGER

from ...common.callback_guard import CALLBACK_GUARD
from ...storage import get_lixian_dir_pick_mode
from ...storage.tables import jobs as jobs_tbl
from .http_other_parse import build_preview_text, build_summary_text, classify_url
from .http_other_ui import build_plan_keyboard, build_plan_text, build_preview_keyboard, build_summary_keyboard

biz = get_biz_logger(__name__)


def _cloud115_offdir_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.offdir_picker")


def _cloud115_offline_submit_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.offline_submit")


def _share_resolve_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve")


def _share_resolve_no_tmdb_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve_no_tmdb")


async def start_offdir_picker(*args, **kwargs):
    return await _cloud115_offdir_module().start_offdir_picker(*args, **kwargs)


async def handle_cloud115_offline(*args, **kwargs):
    return await _cloud115_offline_submit_module().handle_cloud115_offline(*args, **kwargs)


async def handle_share_without_tmdb(*args, **kwargs):
    return await _share_resolve_no_tmdb_module().handle_share_without_tmdb(*args, **kwargs)


async def handle_share_link(*args, **kwargs):
    return await _share_resolve_module().handle_share_link(*args, **kwargs)


def _http_other_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HTTP_OTHER)


def _job_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.JOB)


# Unified sessions scope
_H_SCOPE = "h"
_H_SESSION_TTL_SEC = 10 * 60


_SHORT_DOMAINS = {
    "t.co",
    "bit.ly",
    "tinyurl.com",
    "goo.gl",
    "t.ly",
    "is.gd",
    "cutt.ly",
    "reurl.cc",
    "pse.is",
    "s.id",
    "rb.gy",
    "shorturl.at",
    "dwz.cn",
    "suo.im",
    "adf.ly",
}


def _cleanup_h_sessions() -> None:
    # Backward compatible name; actual logic is centralized.
    try:
        SESSION_MANAGER.cleanup()
    except (RuntimeError, ValueError) as e:
        biz.warn_once("⚠️ 非关键异常已忽略：清理会话失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(e).__name__)
        pass


async def send_http_other_summary(
    chat_id: int,
    user_id: int,
    *,
    share_urls: List[str],
    http_other_urls: List[str],
    http_other_ctx: Optional[Dict[str, str]] = None,
    tmdb_id: Optional[int] = None,
    season: Optional[int] = None,
    hint_text: Optional[str] = None,
    wp_path_id: Optional[int] = None,
) -> None:
    """Send the H summary card and create a short-lived session."""
    _cleanup_h_sessions()
    tok = uuid.uuid4().hex[:8]

    urls = list(http_other_urls or [])
    ctx_map = dict(http_other_ctx or {})

    # Default classify + selection
    groups: List[str] = []
    sel: Set[int] = set()
    for i, u in enumerate(urls):
        g, default_checked = classify_url(u, ctx_map.get(u, ""))
        groups.append(g)
        if default_checked:
            sel.add(i)

    SESSION_MANAGER.create(
        _H_SCOPE,
        token=tok,
        chat_id=int(chat_id),
        user_id=int(user_id),
        message_id=0,
        data={
            "share_urls": list(share_urls or []),
            "urls": urls,
            "ctx": ctx_map,
            "groups": groups,
            "sel": sel,
            "page": 0,
            "tmdb_id": int(tmdb_id) if tmdb_id is not None else None,
            "season": int(season) if season is not None else None,
            "hint_text": str(hint_text or "").strip() or None,
            "wp_path_id": int(wp_path_id) if wp_path_id is not None else None,
        },
        ttl_sec=int(_H_SESSION_TTL_SEC),
        sliding=True,
    )

    text = build_summary_text(len(share_urls or []), len(urls))
    kb = build_summary_keyboard(tok, share_n=len(share_urls or []), h_n=len(urls))
    mid = await tg_send_message_ret(chat_id, text, reply_markup=kb)
    if mid:
        it_s = SESSION_MANAGER.get_item(_H_SCOPE, tok, touch=True)
        if it_s:
            it_s.message_id = int(mid)


async def process_http_other_callback(cb: Dict[str, Any]) -> None:  # noqa: C901  # modularity: ignore
    """Handle callbacks whose data starts with _HTTP_OTHER_CB_PREFIX."""
    data = str(cb.get("data") or "").strip()
    cbid = str(cb.get("id") or "").strip()

    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    chat_id = int((chat or {}).get("id") or 0)
    user_id = int((frm or {}).get("id") or 0)
    message_id = int((msg or {}).get("message_id") or 0)
    prefix = _http_other_cb_prefix()

    if not data.startswith(prefix):
        await tg_answer_callback(cbid, "已忽略")
        return

    try:
        rest = data[len(prefix) :]
        parts = rest.split(":")
        action = parts[0]
        tok = parts[1] if len(parts) >= 2 else ""
    except (IndexError, ValueError, TypeError) as e:
        biz.detail("解析回调参数失败", data=data[:50] if data else "N/A", 原因=type(e).__name__)
        await tg_answer_callback(cbid, "参数错误")
        return

    meta = await SESSION_MANAGER.require_callback(
        _H_SCOPE,
        tok,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=cbid,
        answer_cb=tg_answer_callback,
        clear_keyboard=tg_clear_keyboard,
        expire_text="已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        return

    urls: List[str] = list(meta.get("urls") or [])
    groups: List[str] = list(meta.get("groups") or [])
    sel: Set[int] = set(meta.get("sel") or set())

    # No-op / close
    if action in ("noop",):
        await tg_answer_callback(cbid, "")
        return

    if action in ("close",):
        SESSION_MANAGER.pop(_H_SCOPE, tok)
        await tg_answer_callback(cbid, "已关闭")
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, "❌ 已关闭")
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                message_id=message_id,
                原因=type(e).__name__,
            )
            pass
        return

    if action in ("back",):
        await tg_answer_callback(cbid, "")
        text = build_summary_text(len(meta.get("share_urls") or []), len(urls))
        kb = build_summary_keyboard(tok, share_n=len(meta.get("share_urls") or []), h_n=len(urls))
        try:
            await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
        except (RuntimeError, ValueError) as e:
            biz.detail("编辑消息失败，尝试发送新消息", 聊天ID=chat_id, message_id=message_id, 原因=type(e).__name__)
            await tg_send_message(chat_id, text, reply_markup=kb)
        return

    # Share button: idempotent status/retry
    if action in ("share",):
        share_urls = list(meta.get("share_urls") or [])
        if not share_urls:
            await tg_answer_callback(cbid, "本消息无 115 分享链接")
            return

        await tg_answer_callback(cbid, "分享已自动处理（已尝试重试）")

        async def _run() -> None:
            try:
                tmdb_id = meta.get("tmdb_id")
                season = meta.get("season")
                hint_text = meta.get("hint_text")

                if tmdb_id:
                    try:
                        tmdb_id_i = int(tmdb_id)
                    except (ValueError, TypeError) as e:
                        biz.detail(
                            "ℹ️ TMDB ID 转换失败：无法将输入值转换为整数。"
                            "可能原因：输入包含非数字字符或格式不符合预期。"
                            "影响：该条目将被跳过，不影响其他条目处理",
                            tmdb_id=tmdb_id,
                            reason=type(e).__name__,
                        )
                        tmdb_id_i = 0
                    if tmdb_id_i <= 0:
                        await tg_send_message(chat_id, "❌ TMDB id 无效")
                        return

                    season_i: Optional[int] = None
                    if season is not None:
                        try:
                            season_i = int(season)
                        except (ValueError, TypeError) as e:
                            biz.detail("季数转换失败", season=season, 原因=type(e).__name__)
                            season_i = None

                    for su in share_urls:
                        reply = await handle_share_link(
                            chat_id,
                            tmdb_id_i,
                            str(su),
                            season=season_i,
                            media_type=("tv" if season_i is not None else None),
                        )
                        await tg_send_message_ret(chat_id, reply.text, reply_markup=reply.reply_markup)
                    return

                # No TMDB id: use the normal resolve flow
                for su in share_urls:
                    await handle_share_without_tmdb(
                        chat_id=chat_id,
                        user_id=user_id,
                        share_url=str(su),
                        hint_text=hint_text,
                        season_hint=(int(season) if season is not None and str(season).isdigit() else None),
                    )
            except Exception:
                biz.detail(
                    "ℹ️ HTTP 其他来源分享重试失败：无法完成分享链接处理。"
                    "可能原因：网络异常、API 错误或数据格式问题。"
                    "影响：该分享链接将被跳过，不影响其他链接处理",
                    exc_info=True,
                )

        create_task_logged(_run(), name="http_other_flow", log=biz)
        return

    # Enter preview
    if action in ("offline",):
        if not urls:
            await tg_answer_callback(cbid, "本消息无 H 链接")
            return
        await tg_answer_callback(cbid, "")
        # render page 0
        meta["page"] = 0
        await _render_preview(chat_id, message_id, tok)
        return

    if action == "page":
        try:
            page = int(parts[2]) if len(parts) >= 3 else 0
        except (ValueError, TypeError, IndexError) as e:
            biz.detail("解析页码失败", parts=parts if "parts" in locals() else "N/A", 原因=type(e).__name__)
            page = 0
        page = max(0, page)
        meta["page"] = page
        await tg_answer_callback(cbid, "")
        await _render_preview(chat_id, message_id, tok)
        return

    if action == "toggle":
        try:
            idx = int(parts[2]) if len(parts) >= 3 else -1
        except (ValueError, TypeError, IndexError) as e:
            biz.detail("解析索引失败", parts=parts if "parts" in locals() else "N/A", 原因=type(e).__name__)
            idx = -1
        if idx < 0 or idx >= len(urls):
            await tg_answer_callback(cbid, "选项不存在")
            return

        if idx in sel:
            sel.discard(idx)
        else:
            sel.add(idx)

        meta["sel"] = sel

        await tg_answer_callback(cbid, "")
        await _render_preview(chat_id, message_id, tok)
        return

    if action == "selrec":
        # select all recommended items
        sel2: Set[int] = set(i for i, g in enumerate(groups) if g == "rec")
        meta["sel"] = sel2
        await tg_answer_callback(cbid, "已选推荐")
        await _render_preview(chat_id, message_id, tok)
        return

    if action == "selnone":
        meta["sel"] = set()
        await tg_answer_callback(cbid, "已清空")
        await _render_preview(chat_id, message_id, tok)
        return

    if action == "plan":
        await tg_answer_callback(cbid, "")
        selected_now: Set[int] = set(meta.get("sel") or set())
        text = build_plan_text(urls, selected_now)
        kb = build_plan_keyboard(tok)
        try:
            await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
        except (RuntimeError, ValueError) as e:
            biz.detail("编辑消息失败，尝试发送新消息", 聊天ID=chat_id, message_id=message_id, 原因=type(e).__name__)
            await tg_send_message(chat_id, text, reply_markup=kb)
        return

    if action == "commit":
        guard_key = f"h_commit:{chat_id}:{message_id}:{tok}"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
            if not ok:
                await tg_answer_callback(cbid, "处理中，请勿重复点击")
                return

            sel_now: List[int] = sorted(list(set(meta.get("sel") or set())))
            picked_urls = [urls[i] for i in sel_now if 0 <= i < len(urls)]
            if not picked_urls:
                await tg_answer_callback(cbid, "未选择任何链接")
                return

            await tg_answer_callback(cbid, "已提交")

            # Turn the current message into the "processing" message.
            try:
                await tg_edit_message_clear_kb(chat_id, message_id, f"📥 ⏳ 已收到 {len(picked_urls)} 条离线任务，正在处理…")
            except (RuntimeError, ValueError) as e:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    聊天ID=chat_id,
                    message_id=message_id,
                    原因=type(e).__name__,
                )
                pass

            # Respect dir= override when present.
            wp_override = meta.get("wp_path_id")

            # Mode: ask directory each time (TG only; no UI)
            try:
                ask_each = await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == "ask"
            except (RuntimeError, ValueError) as e:
                biz.detail("获取离线目录选择模式失败，使用默认值", user_id=user_id, 原因=type(e).__name__)
                ask_each = False

            # Delete session now (avoid double-submit)
            SESSION_MANAGER.pop(_H_SCOPE, tok)

            if ask_each and picked_urls:
                # Edit the same message into offdir picker
                await start_offdir_picker(chat_id=chat_id, user_id=user_id, urls=picked_urls, edit_message_id=(message_id or None))
                return

            # Direct submit to configured directory or override
            if bool(get_settings().TG_JOB_ENABLED):
                try:
                    jid = jobs_tbl.create_job(
                        chat_id=int(chat_id),
                        user_id=int(user_id),
                        job_type="h_offline",
                        payload={
                            "chat_id": int(chat_id),
                            "message_id": int(message_id or 0),
                            "user_id": int(user_id),
                            "urls": picked_urls,
                            "wp_path_id_override": wp_override,
                            "ask_each": bool(ask_each),
                        },
                    )
                except (RuntimeError, ValueError) as e:
                    biz.warn(
                        "⚠️ 创建离线任务失败：无法创建后台离线提交任务，已回退为仅展示预览。建议检查任务队列与数据库连接。",
                        聊天ID=chat_id,
                        user_id=user_id,
                        原因=type(e).__name__,
                    )
                    jid = ""

                if jid:
                    kb_cancel = {"inline_keyboard": [[{"text": "取消", "callback_data": f"{_job_cb_prefix()}cancel:{jid}"}]]}
                    try:
                        await tg_edit_message_kb(
                            chat_id,
                            message_id,
                            f"📥 ⏳ 已提交 {len(picked_urls)} 条离线任务，正在处理…\n\nJob: {jid}",
                            reply_markup=kb_cancel,
                        )
                    except (RuntimeError, ValueError) as e:
                        biz.warn_once(
                            "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                            chat_id=chat_id,
                            message_id=message_id,
                            job_id=jid,
                            reason=type(e).__name__,
                        )
                        pass

                    create_task_logged(_run_h_offline_job(jid), name=f"h_offline_job:{jid}", log=biz)
                    return

            # fallback: run inline (legacy behavior)
            msgs = await handle_cloud115_offline(chat_id=chat_id, urls=picked_urls, wp_path_id_override=wp_override, user_id=user_id)
            if msgs:
                first, rest = msgs[0], msgs[1:]
                try:
                    if first.reply_markup:
                        await tg_edit_message_kb(chat_id, message_id, first.text, reply_markup=first.reply_markup)
                    else:
                        await tg_edit_message_clear_kb(chat_id, message_id, first.text)
                except (RuntimeError, ValueError) as e:
                    biz.detail("编辑消息失败，尝试发送新消息", 聊天ID=chat_id, message_id=message_id, 原因=type(e).__name__)
                    await tg_send_message(chat_id, first.text, reply_markup=first.reply_markup)
                for m in rest:
                    await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)
            return

    await tg_answer_callback(cbid, "未知操作")


async def _render_preview(chat_id: int, message_id: int, tok: str) -> None:
    it_s = SESSION_MANAGER.get_item(_H_SCOPE, tok, touch=True)
    meta = (it_s.data if it_s else {}) or {}
    if not it_s:
        try:
            await tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                message_id=message_id,
                原因=type(e).__name__,
            )
            pass
        return
    urls: List[str] = list(meta.get("urls") or [])
    groups: List[str] = list(meta.get("groups") or [])
    sel: Set[int] = set(meta.get("sel") or set())

    page = int(meta.get("page") or 0)
    page_size = 8
    total = len(urls)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    meta["page"] = page

    start = page * page_size
    end = min(total, start + page_size)
    page_items = list(range(start, end))

    text = build_preview_text(urls, groups, sel, page, page_items)
    kb = build_preview_keyboard(tok, page=page, total_pages=total_pages, items=page_items, sel=sel)

    try:
        await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
    except (RuntimeError, ValueError) as e:
        biz.detail("编辑消息失败，尝试发送新消息", 聊天ID=chat_id, message_id=message_id, 原因=type(e).__name__)
        await tg_send_message(chat_id, text, reply_markup=kb)


HTTP_OTHER_CB_PREFIX: str
_HTTP_OTHER_CB_PREFIX: str

__all__ = [
    "HTTP_OTHER_CB_PREFIX",
    "_HTTP_OTHER_CB_PREFIX",
    "send_http_other_summary",
    "process_http_other_callback",
]


def __getattr__(name: str):
    if name in {"HTTP_OTHER_CB_PREFIX", "_HTTP_OTHER_CB_PREFIX"}:
        return _http_other_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


async def _run_h_offline_job(job_id: str) -> None:  # noqa: C901  # modularity: ignore
    """Background job runner for 'http_other -> cloud115 offline submit'."""
    import asyncio as _asyncio

    try:
        job = jobs_tbl.get_job(job_id)
    except (RuntimeError, ValueError) as e:
        biz.warn("⚠️ 获取任务状态失败：无法读取任务信息，页面可能无法刷新最新状态。建议检查数据库连接与任务表。", job_id=job_id, 原因=type(e).__name__)
        job = None
    if not job:
        return

    chat_id = int(job.get("chat_id") or 0)
    user_id = int(job.get("user_id") or 0)
    payload = job.get("payload") or {}
    message_id = int(payload.get("message_id") or 0)
    urls = payload.get("urls") or []
    wp_override = payload.get("wp_path_id_override")
    ask_each = bool(payload.get("ask_each"))

    try:
        jobs_tbl.update_job(job_id, status="running", progress=0.05, message="running")
    except (RuntimeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            job_id=job_id,
            原因=type(e).__name__,
        )
        pass

    # cancel before start
    try:
        if (jobs_tbl.get_job(job_id) or {}).get("cancel_requested"):
            raise _asyncio.CancelledError()
    except _asyncio.CancelledError:
        try:
            jobs_tbl.update_job(job_id, status="cancelled", progress=1.0, message="cancelled")
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                job_id=job_id,
                原因=type(e).__name__,
            )
            pass
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, "✅ 已取消")
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                message_id=message_id,
                原因=type(e).__name__,
            )
            pass
        return
    except (RuntimeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：检查任务取消状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            job_id=job_id,
            原因=type(e).__name__,
        )
        pass

    try:
        if ask_each:
            await start_offdir_picker(chat_id=chat_id, urls=list(urls), user_id=user_id, message_id=message_id)
            try:
                jobs_tbl.update_job(job_id, status="done", progress=1.0, message="picker_started")
            except (RuntimeError, ValueError) as e:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    job_id=job_id,
                    原因=type(e).__name__,
                )
                pass
            return

        msgs = await handle_cloud115_offline(chat_id=chat_id, urls=list(urls), wp_path_id_override=wp_override, user_id=user_id)
        try:
            jobs_tbl.update_job(job_id, status="done", progress=1.0, message="done", result={"messages": len(msgs or [])})
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                job_id=job_id,
                原因=type(e).__name__,
            )
            pass

        if msgs:
            first, rest = msgs[0], msgs[1:]
            try:
                if first.reply_markup:
                    await tg_edit_message_kb(chat_id, message_id, first.text, reply_markup=first.reply_markup)
                else:
                    await tg_edit_message_clear_kb(chat_id, message_id, first.text)
            except (RuntimeError, ValueError) as e:
                biz.detail("编辑消息失败，尝试发送新消息", 聊天ID=chat_id, message_id=message_id, 原因=type(e).__name__)
                await tg_send_message(chat_id, first.text, reply_markup=first.reply_markup)

            for m in rest:
                try:
                    if (jobs_tbl.get_job(job_id) or {}).get("cancel_requested"):
                        try:
                            jobs_tbl.update_job(job_id, status="cancelled", message="cancelled_midway")
                        except (RuntimeError, ValueError) as e:
                            biz.warn_once(
                                "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                                job_id=job_id,
                                原因=type(e).__name__,
                            )
                            pass
                        break
                except (RuntimeError, ValueError) as e:
                    biz.warn_once(
                        "⚠️ 非关键异常已忽略：检查任务取消状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        job_id=job_id,
                        原因=type(e).__name__,
                    )
                    pass
                await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)

    except _asyncio.CancelledError:
        try:
            jobs_tbl.update_job(job_id, status="cancelled", progress=1.0, message="cancelled")
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                job_id=job_id,
                原因=type(e).__name__,
            )
            pass
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, "✅ 已取消")
        except (RuntimeError, ValueError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                message_id=message_id,
                原因=type(e).__name__,
            )
            pass
    except Exception as e:
        try:
            jobs_tbl.update_job(job_id, status="failed", progress=1.0, message=str(e))
        except (RuntimeError, ValueError) as e2:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：更新任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                job_id=job_id,
                原因=type(e2).__name__,
            )
            pass
        try:
            await tg_edit_message_clear_kb(chat_id, message_id, f"❌ 处理失败: {e}")
        except (RuntimeError, ValueError) as e2:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                message_id=message_id,
                原因=type(e2).__name__,
            )
            pass
