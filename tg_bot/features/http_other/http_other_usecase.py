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
from dataclasses import asdict
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional, Set

from core.log_helper import log_helper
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
from tg_bot.common.outmsg import user_error_text
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.common.settings_flags import settings_bool

from ...common.callback_guard import CALLBACK_GUARD
from ...storage import get_lixian_dir_pick_mode
from ...storage.tables import jobs as jobs_tbl
from .http_other_parse import build_preview_text, build_summary_text, classify_url
from .http_other_ui import build_plan_keyboard, build_plan_text, build_preview_keyboard, build_summary_keyboard

biz = get_biz_logger(__name__)


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("http_other.usecase.")
    return f"{owner}:{reason}"


@log_helper
def _warn_http_other(
    message: str,
    *,
    site: str,
    reason: str,
    exc: BaseException | None = None,
    once: bool = True,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    if exc is not None and exc_info is False:
        exc_info = True
    owner_reason = _owner_reason(site, reason)
    from core.exceptions import build_degraded_context

    payload = {
        "key": f"http_other.usecase:{owner_reason}",
        "site": site,
        "reason": owner_reason,
        "degraded": asdict(
            build_degraded_context(
                source=site,
                reason=owner_reason,
                recovered_by="http_other.usecase.warn_once",
                impact_scope="http_other",
            )
        ),
        "exc_info": exc_info,
        **kwargs,
    }
    if once:
        biz.warn_once(message, **payload)
    else:
        biz.warn(message, **payload)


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


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _receipt_module() -> ModuleType:
    # 用时再导入：不少测试把 tg_bot.common 换成空包后直接执行本文件
    return import_module("tg_bot.common.receipt")


_OFFLINE_FAIL_ACTION = "离线提交"
_CANCELLED_BEFORE_START_TEXT = "✅ 已取消：没有提交任何链接"
_CANCEL_TOO_LATE_NOTE = "ℹ️ 收到取消请求时，离线任务已经提交到 115，撤不回了。不需要的话，请到 115 的离线下载列表里删除。"
_INTERRUPTED_SUBMIT_TEXT = "⚠️ 离线提交被中断（服务正在停止）：部分链接可能已经提交到 115，请到 115 的离线下载列表里确认，缺的再重新发送。"
_INTERRUPTED_PICKER_TEXT = "⚠️ 目录选择被中断（服务正在停止）：没有提交任何链接，请重新发送链接。"


async def _send_later_receipt(chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]], *, scope: str) -> None:
    """首条以后的回执逐条发：一条发不出去只记告警，不能挡住后面的回执（任务已经提交，用户得看到结果）。"""
    try:
        await tg_send_message_ret(chat_id, text, reply_markup=reply_markup)
    except Exception as e:
        _warn_http_other(
            "⚠️ HTTP 其他离线回执发送失败：这一条回执没发出去，后面的回执照常发送；离线任务已经提交，不要重复提交。建议：检查 Telegram 连通性。",
            site="http_other.usecase._deliver_offline_receipts.send",
            reason="receipt_send_failed",
            exc=e,
            once=False,
            chat_id=chat_id,
            scope=scope,
        )


async def _deliver_offline_receipts(chat_id: int, message_id: int, msgs: List[Any], *, scope: str) -> None:
    """首条回执写进「正在处理…」那条消息（编辑结果说不准时改发并删掉原消息），其余回执逐条发送。"""
    if not msgs:
        return
    first, rest = msgs[0], msgs[1:]

    async def _edit() -> Optional[bool]:
        if first.reply_markup:
            return await tg_edit_message_kb(chat_id, message_id, first.text, reply_markup=first.reply_markup)
        return await tg_edit_message_clear_kb(chat_id, message_id, first.text)

    await _receipt_module().deliver_receipt(
        chat_id=chat_id,
        message_id=message_id,
        text=first.text,
        edit=_edit,
        scope=scope,
        reply_markup=first.reply_markup,
        send=tg_send_message_ret,
    )
    for m in rest:
        await _send_later_receipt(chat_id, m.text, m.reply_markup, scope=scope)


async def _deliver_final_text(chat_id: int, message_id: int, text: str, *, scope: str) -> None:
    """取消 / 失败这类最终状态写进原消息并清掉按钮；编辑结果说不准时改发，原消息不会一直停在「正在处理…」。"""

    async def _edit() -> Optional[bool]:
        return await tg_edit_message_clear_kb(chat_id, message_id, text)

    await _receipt_module().deliver_receipt(chat_id=chat_id, message_id=message_id, text=text, edit=_edit, scope=scope, send=tg_send_message_ret)


# Unified sessions scope
_H_SCOPE = "h"
_H_SESSION_TTL_SEC = 10 * 60
_H_SHARE_DONE_KEY = "_share_done"
_H_SHARE_DONE_URLS_KEY = "_share_done_urls"
_H_SHARE_INFLIGHT_KEY = "_share_inflight"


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
        _warn_http_other(
            "⚠️ HTTP 其他会话清理失败：已忽略本次 cleanup 失败，主流程继续。建议：检查会话管理器状态。",
            site="http_other.usecase._cleanup_h_sessions.cleanup",
            reason="session_cleanup_failed",
            exc=e,
        )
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
            "sel": sorted(sel),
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
            _warn_http_other(
                "⚠️ HTTP 其他关闭回调清除键盘失败：已忽略本次清理失败，关闭状态仍已记录。建议：检查 Telegram 消息编辑权限。",
                site="http_other.usecase.process_http_other_callback.close.clear_keyboard",
                reason="clear_keyboard_failed",
                exc=e,
                chat_id=chat_id,
                message_id=message_id,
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
            _warn_http_other(
                "⚠️ HTTP 其他返回汇总编辑消息失败：已回退为发送新消息。建议：检查 Telegram 消息是否仍可编辑。",
                site="http_other.usecase.process_http_other_callback.back.edit_message",
                reason="edit_message_fallback",
                exc=e,
                chat_id=chat_id,
                message_id=message_id,
            )
            await tg_send_message(chat_id, text, reply_markup=kb)
        return

    # Share button: idempotent status/retry
    if action in ("share",):
        share_urls = [str(su) for su in list(meta.get("share_urls") or [])]
        if not share_urls:
            await tg_answer_callback(cbid, "本消息无 115 分享链接")
            return
        done_urls = {str(su) for su in list(meta.get(_H_SHARE_DONE_URLS_KEY) or [])}
        if done_urls and all(str(su) in done_urls for su in share_urls):
            meta[_H_SHARE_DONE_KEY] = True
        if meta.get(_H_SHARE_DONE_KEY):
            await tg_answer_callback(cbid, "已处理，无需重复点击")
            return
        if meta.get(_H_SHARE_INFLIGHT_KEY):
            await tg_answer_callback(cbid, "处理中，请勿重复点击")
            return

        meta[_H_SHARE_INFLIGHT_KEY] = True
        await tg_answer_callback(cbid, "分享已自动处理（已尝试重试）")

        async def _run() -> None:
            tmdb_id: Any = None
            completed = False
            try:
                tmdb_id = meta.get("tmdb_id")
                season = meta.get("season")
                hint_text = meta.get("hint_text")
                done_urls = {str(su) for su in list(meta.get(_H_SHARE_DONE_URLS_KEY) or [])}
                pending_urls = [str(su) for su in share_urls if str(su) not in done_urls]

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
                        completed = True
                        return

                    season_i: Optional[int] = None
                    if season is not None:
                        try:
                            season_i = int(season)
                        except (ValueError, TypeError) as e:
                            biz.detail("季数转换失败", season=season, 原因=type(e).__name__)
                            season_i = None

                    for su in pending_urls:
                        reply = await handle_share_link(
                            chat_id,
                            tmdb_id_i,
                            su,
                            user_id=user_id,
                            season=season_i,
                            media_type=("tv" if season_i is not None else None),
                        )
                        done_urls.add(su)
                        meta[_H_SHARE_DONE_URLS_KEY] = list(done_urls)
                        await tg_send_message_ret(chat_id, reply.text, reply_markup=reply.reply_markup)
                    completed = all(str(su) in done_urls for su in share_urls)
                    return

                # No TMDB id: use the normal resolve flow
                for su in pending_urls:
                    try:
                        await handle_share_without_tmdb(
                            chat_id=chat_id,
                            user_id=user_id,
                            share_url=su,
                            hint_text=hint_text,
                            season_hint=(int(season) if season is not None and str(season).isdigit() else None),
                        )
                    except Exception as e:
                        _warn_http_other(
                            "⚠️ HTTP 其他分享处理委托失败：已跳过当前分享链接，不影响其他链接处理。建议：检查 share resolver 日志。",
                            site="tg_bot.features.share.resolve_no_tmdb.handle_share_without_tmdb",
                            reason="share_resolve_delegate_failed",
                            exc=e,
                            chat_id=chat_id,
                            user_id=user_id,
                            share_url=su,
                            share_count=len(share_urls),
                            exc_info=True,
                        )
                        continue
                    done_urls.add(su)
                    meta[_H_SHARE_DONE_URLS_KEY] = list(done_urls)
                completed = all(str(su) in done_urls for su in share_urls)
                return
            except Exception as e:
                if tmdb_id:
                    site = "tg_bot.features.share.resolve.handle_share_link"
                    reason = "share_resolve_tmdb_delegate_failed"
                else:
                    site = "tg_bot.features.share.resolve_no_tmdb.handle_share_without_tmdb"
                    reason = "share_resolve_delegate_failed"
                _warn_http_other(
                    "⚠️ HTTP 其他分享处理委托失败：已跳过本次分享重试，不影响其他链接处理。建议：检查 share resolver 日志。",
                    site=site,
                    reason=reason,
                    exc=e,
                    chat_id=chat_id,
                    user_id=user_id,
                    share_count=len(share_urls),
                    exc_info=True,
                )
            finally:
                meta[_H_SHARE_INFLIGHT_KEY] = False
                if completed:
                    meta[_H_SHARE_DONE_KEY] = True

        coro = _run()
        try:
            create_task_logged(coro, name="http_other_flow", log=biz)
        except Exception:
            meta[_H_SHARE_INFLIGHT_KEY] = False
            coro.close()
            raise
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
            _warn_http_other(
                "⚠️ HTTP 其他计划页编辑消息失败：已回退为发送新消息。建议：检查 Telegram 消息是否仍可编辑。",
                site="http_other.usecase.process_http_other_callback.plan.edit_message",
                reason="edit_message_fallback",
                exc=e,
                chat_id=chat_id,
                message_id=message_id,
            )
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

            wp_override = meta.get("wp_path_id")
            try:
                ask_each = await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == "ask"
            except Exception as e:
                _warn_http_other(
                    "⚠️ 获取离线目录选择模式失败：本次未提交，保留选择清单。建议：检查数据库状态后重试。",
                    site="http_other.usecase.process_http_other_callback.commit.directory_mode",
                    reason="directory_mode_unavailable",
                    exc=e,
                    chat_id=chat_id,
                    user_id=user_id,
                )
                await tg_answer_callback(cbid, "无法读取目录设置，本次未提交，请稍后重试")
                return

            await tg_answer_callback(cbid, "已提交")

            # Turn the current message into the "processing" message.
            try:
                await tg_edit_message_clear_kb(chat_id, message_id, f"📥 ⏳ 已收到 {len(picked_urls)} 条离线任务，正在处理…")
            except (RuntimeError, ValueError) as e:
                _warn_http_other(
                    "⚠️ HTTP 其他提交提示编辑失败：已忽略本次处理态更新，离线提交继续。建议：检查 Telegram 消息编辑权限。",
                    site="http_other.usecase.process_http_other_callback.commit.edit_processing_message",
                    reason="edit_processing_message_failed",
                    exc=e,
                    chat_id=chat_id,
                    message_id=message_id,
                )
                pass

            # Delete session now (avoid double-submit)
            SESSION_MANAGER.pop(_H_SCOPE, tok)

            if ask_each and picked_urls:
                # Edit the same message into offdir picker
                await start_offdir_picker(chat_id=chat_id, user_id=user_id, urls=picked_urls, edit_message_id=(message_id or None))
                return

            # Direct submit to configured directory or override
            if settings_bool(getattr(get_settings(), "TG_JOB_ENABLED", False), default=False):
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
                    _warn_http_other(
                        "⚠️ 创建离线任务失败：无法创建后台离线提交任务，已回退为仅展示预览。建议检查任务队列与数据库连接。",
                        site="http_other.usecase.process_http_other_callback.commit.create_job",
                        reason="job_create_failed",
                        exc=e,
                        once=False,
                        chat_id=chat_id,
                        user_id=user_id,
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
                        _warn_http_other(
                            "⚠️ HTTP 其他任务消息编辑失败：已忽略取消按钮渲染失败，后台任务继续。建议：检查 Telegram 消息编辑权限。",
                            site="http_other.usecase.process_http_other_callback.commit.edit_job_message",
                            reason="edit_job_message_failed",
                            exc=e,
                            chat_id=chat_id,
                            message_id=message_id,
                            job_id=jid,
                        )
                        pass

                    create_task_logged(_run_h_offline_job(jid), name=f"h_offline_job:{jid}", log=biz)
                    return

            # fallback: run inline (legacy behavior)
            try:
                msgs = list(await handle_cloud115_offline(chat_id=chat_id, urls=picked_urls, wp_path_id_override=wp_override, user_id=user_id) or [])
            except Exception as e:
                _warn_http_other(
                    "⚠️ HTTP 其他离线提交委托失败：已把「正在处理…」改成失败提示。建议：检查 cloud115 offline submit 日志。",
                    site="tg_bot.features.cloud115.offline_submit.handle_cloud115_offline",
                    reason="cloud115_offline_delegate_failed",
                    exc=e,
                    once=False,
                    chat_id=chat_id,
                    user_id=user_id,
                )
                await _deliver_final_text(chat_id, message_id, user_error_text(_OFFLINE_FAIL_ACTION, e), scope="http_other.commit")
                return
            await _deliver_offline_receipts(chat_id, message_id, msgs, scope="http_other.commit")
            return

    await tg_answer_callback(cbid, "未知操作")


async def _render_preview(chat_id: int, message_id: int, tok: str) -> None:
    it_s = SESSION_MANAGER.get_item(_H_SCOPE, tok, touch=True)
    meta = (it_s.data if it_s else {}) or {}
    if not it_s:
        try:
            await tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            _warn_http_other(
                "⚠️ HTTP 其他预览会话过期清除键盘失败：已忽略本次清理失败，过期流程继续。建议：检查 Telegram 消息编辑权限。",
                site="http_other.usecase._render_preview.expired.clear_keyboard",
                reason="clear_keyboard_failed",
                exc=e,
                chat_id=chat_id,
                message_id=message_id,
            )
            pass
        return
    urls: List[str] = list(meta.get("urls") or [])
    groups: List[str] = list(meta.get("groups") or [])
    sel: Set[int] = set(meta.get("sel") or set())

    page = _safe_int(meta.get("page"), 0)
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
        _warn_http_other(
            "⚠️ HTTP 其他预览编辑消息失败：已回退为发送新消息。建议：检查 Telegram 消息是否仍可编辑。",
            site="http_other.usecase._render_preview.edit_message",
            reason="edit_message_fallback",
            exc=e,
            chat_id=chat_id,
            message_id=message_id,
        )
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
        _warn_http_other(
            "⚠️ HTTP 其他离线任务读取失败：无法读取任务信息，页面可能无法刷新最新状态。建议：检查数据库连接与任务表。",
            site="http_other.usecase._run_h_offline_job.load_job",
            reason="job_load_failed",
            exc=e,
            once=False,
            job_id=job_id,
        )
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
        _warn_http_other(
            "⚠️ HTTP 其他离线任务状态更新失败：已忽略 running 状态写入失败，任务继续执行。建议：检查任务表写入状态。",
            site="http_other.usecase._run_h_offline_job.mark_running",
            reason="job_status_update_failed",
            exc=e,
            job_id=job_id,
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
            _warn_http_other(
                "⚠️ HTTP 其他离线任务取消状态更新失败：已忽略 cancelled 状态写入失败，取消流程继续。建议：检查任务表写入状态。",
                site="http_other.usecase._run_h_offline_job.cancel_before_start.mark_cancelled",
                reason="job_status_update_failed",
                exc=e,
                job_id=job_id,
            )
            pass
        await _deliver_final_text(chat_id, message_id, _CANCELLED_BEFORE_START_TEXT, scope="http_other.job")
        return
    except (RuntimeError, ValueError) as e:
        _warn_http_other(
            "⚠️ HTTP 其他离线任务取消状态检查失败：已忽略本次检查失败，任务继续执行。建议：检查任务表读取状态。",
            site="http_other.usecase._run_h_offline_job.check_cancel_before_start",
            reason="job_cancel_check_failed",
            exc=e,
            job_id=job_id,
        )
        pass

    # 链接交给 115（或交给目录选择）以后，这条消息归最终回执 / 选择器：之后出什么错都不能再把它改成「已取消」「失败」，
    # 否则用户以为没提交，又整批重发一遍。
    active_delegate: str | None = None
    handed_off = False
    try:
        if ask_each:
            active_delegate = "cloud115_offdir_picker"
            await start_offdir_picker(chat_id=chat_id, user_id=user_id, urls=list(urls), edit_message_id=(message_id or None))
            handed_off = True
            active_delegate = None
            try:
                jobs_tbl.update_job(job_id, status="done", progress=1.0, message="picker_started")
            except (RuntimeError, ValueError) as e:
                _warn_http_other(
                    "⚠️ HTTP 其他目录选择任务状态更新失败：已忽略 done 状态写入失败，目录选择已启动。建议：检查任务表写入状态。",
                    site="http_other.usecase._run_h_offline_job.offdir_picker.mark_done",
                    reason="job_status_update_failed",
                    exc=e,
                    job_id=job_id,
                )
                pass
            return

        active_delegate = "cloud115_offline_submit"
        msgs = list(await handle_cloud115_offline(chat_id=chat_id, urls=list(urls), wp_path_id_override=wp_override, user_id=user_id) or [])
        handed_off = True
        active_delegate = None
        # 提交中途点的取消拦不住已经开始的提交：照常发完回执，再补一句撤不回
        cancel_too_late = _cancel_requested_after_submit(job_id)
        result: Dict[str, Any] = {"messages": len(msgs)}
        if cancel_too_late:
            result["cancel_too_late"] = True
        try:
            jobs_tbl.update_job(job_id, status="done", progress=1.0, message="done", result=result)
        except Exception as e:  # 状态写不进去也要把回执发出去
            _warn_http_other(
                "⚠️ HTTP 其他离线任务完成状态更新失败：已忽略 done 状态写入失败，处理结果仍会展示。建议：检查任务表写入状态。",
                site="http_other.usecase._run_h_offline_job.mark_done",
                reason="job_status_update_failed",
                exc=e,
                job_id=job_id,
            )
        await _deliver_offline_receipts(chat_id, message_id, msgs, scope="http_other.job")
        if cancel_too_late:
            await _send_later_receipt(chat_id, _CANCEL_TOO_LATE_NOTE, None, scope="http_other.job")

    except _asyncio.CancelledError:
        # 只有服务停止时才会走到这里（用户点的取消在开始前检查）。已经交出去的消息不动，回执以已经发出的为准。
        # 处理完照常往上抛：任务算被取消，不算正常结束
        if handed_off:
            raise
        try:
            jobs_tbl.update_job(job_id, status="cancelled", progress=1.0, message="interrupted")
        except (RuntimeError, ValueError) as e:
            _warn_http_other(
                "⚠️ HTTP 其他离线任务取消状态更新失败：已忽略 cancelled 状态写入失败，取消流程继续。建议：检查任务表写入状态。",
                site="http_other.usecase._run_h_offline_job.cancelled.mark_cancelled",
                reason="job_status_update_failed",
                exc=e,
                job_id=job_id,
            )
            pass
        interrupted_text = _INTERRUPTED_PICKER_TEXT if active_delegate == "cloud115_offdir_picker" else _INTERRUPTED_SUBMIT_TEXT
        try:
            # 服务正在停止：只编辑一次，不改发，不拖慢停机
            await tg_edit_message_clear_kb(chat_id, message_id, interrupted_text)
        except (RuntimeError, ValueError) as e:
            _warn_http_other(
                "⚠️ HTTP 其他离线任务中断提示编辑失败：已忽略本次 UI 更新失败，任务状态不受影响。建议：检查 Telegram 消息编辑权限。",
                site="http_other.usecase._run_h_offline_job.cancelled.edit_interrupted_message",
                reason="edit_message_failed",
                exc=e,
                chat_id=chat_id,
                message_id=message_id,
            )
            pass
        raise
    except Exception as e:
        if handed_off:
            _warn_http_other(
                "⚠️ HTTP 其他离线任务在链接交出去以后出错：链接已经提交（或已进入目录选择），回执可能没有发全，任务不标记失败。"
                "建议：到 115 离线下载列表里确认结果，不要重复提交。",
                site="http_other.usecase._run_h_offline_job.after_submit",
                reason="after_submit_failed",
                exc=e,
                once=False,
                job_id=job_id,
                chat_id=chat_id,
            )
            return
        if active_delegate == "cloud115_offdir_picker":
            _warn_http_other(
                "⚠️ HTTP 其他目录选择委托失败：已标记后台任务失败。建议：检查 cloud115 offdir picker 日志。",
                site="tg_bot.features.cloud115.offdir_picker.start_offdir_picker",
                reason="cloud115_offdir_delegate_failed",
                exc=e,
                once=False,
                job_id=job_id,
                chat_id=chat_id,
                user_id=user_id,
            )
        elif active_delegate == "cloud115_offline_submit":
            _warn_http_other(
                "⚠️ HTTP 其他离线提交委托失败：已标记后台任务失败。建议：检查 cloud115 offline submit 日志。",
                site="tg_bot.features.cloud115.offline_submit.handle_cloud115_offline",
                reason="cloud115_offline_delegate_failed",
                exc=e,
                once=False,
                job_id=job_id,
                chat_id=chat_id,
                user_id=user_id,
            )
        try:
            jobs_tbl.update_job(job_id, status="failed", progress=1.0, message=str(e))
        except (RuntimeError, ValueError) as e2:
            _warn_http_other(
                "⚠️ HTTP 其他离线任务失败状态更新失败：已忽略 failed 状态写入失败，错误提示仍会尝试发送。建议：检查任务表写入状态。",
                site="http_other.usecase._run_h_offline_job.mark_failed",
                reason="job_status_update_failed",
                exc=e2,
                job_id=job_id,
            )
            pass
        await _deliver_final_text(chat_id, message_id, user_error_text(_OFFLINE_FAIL_ACTION, e), scope="http_other.job")


def _cancel_requested_after_submit(job_id: str) -> bool:
    """提交完以后再看一眼：用户是不是在提交途中点了取消。读不到就当没点，回执照常发。"""
    try:
        return bool((jobs_tbl.get_job(job_id) or {}).get("cancel_requested"))
    except Exception as e:
        _warn_http_other(
            "⚠️ HTTP 其他离线任务取消状态检查失败：已忽略本次检查失败，回执照常发送。建议：检查任务表读取状态。",
            site="http_other.usecase._run_h_offline_job.check_cancel_after_submit",
            reason="job_cancel_check_failed",
            exc=e,
            job_id=job_id,
        )
        return False
