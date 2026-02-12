from __future__ import annotations

import asyncio
from core.logging import get_biz_logger
import hashlib
import re
import sys
from urllib.parse import urlparse
import uuid
from typing import Any, Dict, List, Optional

import httpx

from ports.settings_provider import get_settings
from core.metrics import metrics
from core.logging import set_kind as set_kind_global, set_trace_id as set_trace_id_global



# Feature facades (dispatcher should not depend on internal module layout)
from ..features import account as acc
from ..features import cloud115 as c115
from ..features import http_other as hof
from ..features import mediahelp as mh
from ..features import share as sh

from ..common.menu import (
    _MENU_CB_PREFIX,
    _send_help_view,
    _send_link_menu,
    _send_lixian_menu,
    _send_main_menu,
)
from ..common.parser import parse_incoming_text
from .command_router import handle_command
from .text_router import handle_text
from ..common.pick_ui import CB_PREFIX
from ..common.callback_router import dispatch_callback, prefix_route
from ..common.context import UpdateContext
from ..common.log_ctx import build_log_prefix

from ..storage import get_lixian_dir_pick_mode, init_db, set_lixian_dir_pick_mode
from ports.tg_bot_api import tg_answer_callback, tg_edit_message, tg_edit_message_kb, tg_send_message, tg_send_message_ret
from ..common.outmsg import TgOutMessage

biz = get_biz_logger(__name__)


def _tg_audit_max_len() -> int:
    """Return max_len for Telegram audit logging.

    Audit logging is ALWAYS enabled (per user request). Only length is configurable.
    """
    try:
        s = get_settings()
        ml = getattr(s, "TG_BOT_AUDIT_MAX_LEN", 2000)
        try:
            max_len = int(ml) if ml is not None else 2000
        except (TypeError, ValueError):
            max_len = 2000
        if max_len < 120:
            max_len = 120
        return max_len
    except Exception as e:
        biz.detail("ignored exception in _tg_audit_max_len", exc_info=True)
        return 2000


def _tg_audit_trim(s: str, max_len: int) -> str:
    ss = str(s or "")
    ss = ss.replace("\r", "").rstrip("\n")
    if max_len and len(ss) > max_len:
        return ss[: max(0, max_len - 1)] + "…"
    return ss


_MAGNET_BTIH_RE = re.compile(r"(?i)magnet:\?xt=urn:btih:([a-z0-9]{16,64})")
_URL_RE = re.compile(r"(?i)\bhttps?://\S+")
_ED2K_RE = re.compile(r"(?i)\bed2k://")


def _tg_audit_hash(s: str) -> str:
    s2 = str(s or "")
    if not s2:
        return ""
    return hashlib.sha1(s2.encode("utf-8")).hexdigest()[:10]


def _tg_audit_cb_meta(data: str) -> Dict[str, Any]:
    d = str(data or "")
    meta: Dict[str, Any] = {
        "cb_len": len(d),
        "cb_hash": _tg_audit_hash(d) if d else "",
        "cb_prefix": None,
        "cb_kind": None,
    }
    if not d:
        return meta
    # Prefer full prefix (e.g. 'tgm:'), fallback to first token
    for pref in ("tgm:", "tgp:", "acc:", "tgh:", "115qr:", "115qrs:", "115dir:", "115offdir:", "115dup:", "115copy:", "job:", "dbl:"):
        if d.startswith(pref):
            meta["cb_prefix"] = pref
            break
    if not meta["cb_prefix"]:
        meta["cb_prefix"] = (d.split(":", 1)[0].strip() + ":") if ":" in d else None
    kind = d.split(":", 1)[0].strip()
    if kind:
        meta["cb_kind"] = kind[:40]
    return meta


def _tg_audit_text_meta(text: str) -> Dict[str, Any]:
    t = str(text or "").strip()
    meta: Dict[str, Any] = {
        "input_len": len(t),
        "input_hash": _tg_audit_hash(t) if t else "",
        "input_kind": "empty" if not t else "text",
        "btih": None,
        "domain": None,
        "cmd": None,
    }
    if not t:
        return meta

    m = _MAGNET_BTIH_RE.search(t)
    if m:
        meta["input_kind"] = "magnet"
        meta["btih"] = (m.group(1) or "")[:16]
        return meta

    if _ED2K_RE.search(t):
        meta["input_kind"] = "ed2k"
        return meta

    m2 = _URL_RE.search(t)
    if m2:
        meta["input_kind"] = "url"
        u = m2.group(0) or ""
        try:
            meta["domain"] = (urlparse(u).netloc or "").lower() or None
        except Exception:
            meta["domain"] = None
        return meta

    if t.startswith("/"):
        meta["input_kind"] = "command"
        cmd = t.split()[0].lstrip("/").strip().lower()
        meta["cmd"] = cmd[:32] if cmd else None
        return meta

    meta["input_kind"] = "text"
    return meta


def _tg_semantic_action_from_text(meta: Dict[str, Any]) -> str:
    kind = str(meta.get("input_kind") or "")
    if kind == "magnet":
        return "提交磁力链接"
    if kind == "ed2k":
        return "提交 ED2K 链接"
    if kind == "url":
        return "提交网址链接"
    if kind == "command":
        cmd = meta.get("cmd")
        return f"输入命令 /{cmd}" if cmd else "输入命令"
    if kind == "text":
        return "输入文本"
    return "发送消息"


_MENU_ACTION_MAP = {
    "go:main": "返回主菜单",
    "go:lixian": "打开离线下载",
    "go:link": "打开分享链接",
    "go:hotlist": "打开热榜订阅",
    "go:account": "打开账号信息",
    "go:help": "查看帮助",
    "act:chatid": "查看 Chat ID",
    "act:115login": "开始 115 扫码登录",
    "act:dir": "选择离线目录",
    "act:dirpick": "切换提交前选目录",
    "act:dirreset": "恢复默认目录",
    "act:queue": "查看离线队列",
    "act:sub": "查看订阅列表",
    "act:runmenu": "执行订阅",
}


def _tg_semantic_action_from_callback(*, data: str, cb_meta: Dict[str, Any], matched_route: str | None = None) -> str:
    d = str(data or "")
    pref = cb_meta.get("cb_prefix")
    # Menu buttons
    if pref == "tgm:":
        rest = d[len("tgm:") :]
        key = rest.split(":", 1)
        k = rest.strip()
        # normalize: first two segments, e.g. go:lixian
        parts = rest.split(":")
        if len(parts) >= 2:
            k2 = f"{parts[0]}:{parts[1]}"
        else:
            k2 = k
        return _MENU_ACTION_MAP.get(k2, "菜单操作")

    # Pick UI
    if pref == "tgp:":
        return "选择项"

    if pref == "acc:":
        return "账号操作"

    if pref in ("115dir:", "115offdir:"):
        return "选择 115 目录"

    if pref in ("115qr:", "115qrs:"):
        return "115 扫码登录"

    if pref == "115dup:":
        return "115 去重操作"

    if pref == "dbl:":
        return "热榜订阅操作"

    # Route name fallback mapping
    r = (matched_route or "").lower()
    if r:
        if "hotlist" in r or "douban" in r:
            return "热榜订阅操作"
        if "lixian" in r or "offline" in r:
            return "离线下载操作"
        if "share" in r or "link" in r:
            return "分享链接操作"
        if "account" in r or "acc" in r:
            return "账号操作"
        if "settings" in r or "config" in r:
            return "设置操作"
        if "dir" in r and ("pick" in r or "choose" in r):
            return "选择目录"
    return "按钮操作"

from .auth import _normalize_allowed_user_ids, _is_authorized

from .dispatcher_cb_routes import build_callback_routes

# Lazily build ordered callback route table (order defines priority).
# Avoid heavy import-time side effects (settings load/validation) during unit tests or tooling.
_CB_ROUTES = None


def _get_cb_routes():
    global _CB_ROUTES
    if _CB_ROUTES is None:
        _CB_ROUTES = build_callback_routes()
    return _CB_ROUTES


# NOTE: Telegra URL resolving logic lives in tg_bot.app.text_handlers.
# Dispatcher intentionally stays thin and does not duplicate resolver code.

async def _run_share_urls(
    *,
    chat_id: int,
    user_id: int,
    share_urls: List[str],
    tmdb_id: Optional[int],
    season: Optional[int],
    hint_text: Optional[str],
) -> None:
    """Run share flow for multiple share links."""
    for share_url in (share_urls or []):
        share_url = str(share_url or '').strip()
        if not share_url:
            continue

        try:
            if tmdb_id:
                season_i: Optional[int] = None
                if season is not None:
                    try:
                        season_i = int(season)
                    except (ValueError, TypeError):
                        biz.detail("⚠️ 解析季数失败", exc_info=True)
                        season_i = None

                reply_raw = await sh.handle_share_link(
                    chat_id,
                    int(tmdb_id),
                    share_url,
                    season=season_i,
                    media_type=("tv" if season_i is not None else None),
                )
                await tg_send_message_ret(chat_id, reply_raw.text, reply_markup=reply_raw.reply_markup)
                continue

            await sh.handle_share_without_tmdb(
                chat_id=chat_id,
                user_id=user_id,
                share_url=share_url,
                hint_text=hint_text,
                season_hint=(int(season) if season is not None else None),
            )
        except Exception as e:
            # Avoid silent "hang" (progress message without a final response) if resolver crashes.
            biz.fail("❌ 分享处理流程崩溃", exc_info=True)
            metrics.inc("share_flow_error")
            try:
                reason = str(e).strip() or type(e).__name__
            except (ValueError, TypeError, AttributeError):
                reason = type(e).__name__
            if len(reason) > 160:
                reason = reason[:158] + "…"
            await tg_send_message_ret(chat_id, f"❌ 分享处理失败：{reason}（已记录日志）")
            continue


async def _run_cloud115_offline_submit(
    *,
    chat_id: int,
    user_id: int,
    urls: List[str],
    wp_path_id_override: Optional[int],
    edit_message_id: Optional[int] = None,
) -> None:
    """Submit offline urls to 115, preserving v14 behavior (dir pick / edit processing)."""
    urls = list(urls or [])
    if not urls:
        return

    # Mode 0: forced override (dir=...)
    if wp_path_id_override:
        # Use the existing message as the processing placeholder when provided.
        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
            except (httpx.HTTPError, asyncio.TimeoutError, OSError):
                biz.detail("⚠️ 编辑离线任务消息失败", exc_info=True)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
            mid = int(processing or 0)

        # Same guard as default mode: never hang forever on placeholder.
        try:
            try:
                s = get_settings()
                flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 30.0) or 30.0)
            except (ValueError, TypeError, AttributeError):
                biz.detail("⚠️ 获取离线任务超时配置失败", exc_info=True)
                flow_timeout = 30.0
            msgs = await asyncio.wait_for(
                c115.handle_cloud115_offline(
                    chat_id=chat_id,
                    urls=urls,
                    wp_path_id_override=wp_path_id_override,
                    user_id=user_id,
                ),
                timeout=flow_timeout if flow_timeout and flow_timeout > 0 else None,
            )
        except asyncio.TimeoutError:
            msgs = [TgOutMessage.plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
        except Exception as e:
            biz.fail("❌ 提交离线任务失败", exc_info=True)
            metrics.inc("cloud115_offline_error")
            try:
                reason = str(e).strip() or type(e).__name__
            except (ValueError, TypeError, AttributeError):
                reason = type(e).__name__
            if len(reason) > 180:
                reason = reason[:178] + "…"
            msgs = [TgOutMessage.plain(f"❌ 提交离线任务失败：{reason}")]

        if not msgs:
            msgs = [TgOutMessage.plain("ℹ️ 已处理（无回执输出）")]
        if mid and msgs:
            first, rest = msgs[0], msgs[1:]
            if first.reply_markup:
                await tg_edit_message_kb(chat_id, mid, first.text, reply_markup=first.reply_markup)
            else:
                await tg_edit_message(chat_id, mid, first.text)
            msgs = rest
        for m in (msgs or []):
            await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)
        return

    # Mode 1: ask directory every time
    try:
        ask_each = (await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == 'ask')
    except (ValueError, TypeError, KeyError, OSError):
        biz.detail("⚠️ 获取离线目录选择模式失败", exc_info=True)
        ask_each = False

    if ask_each and urls:
        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
            except (httpx.HTTPError, asyncio.TimeoutError, OSError):
                biz.detail("⚠️ 编辑加载目录消息失败", exc_info=True)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
            mid = int(processing or 0)
        await c115.start_offdir_picker(chat_id=chat_id, user_id=user_id, urls=urls, edit_message_id=(mid or None))
        return

    # Default: submit to current configured directory
    mid = int(edit_message_id or 0)
    if mid:
        try:
            await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
        except (httpx.HTTPError, asyncio.TimeoutError, OSError):
            biz.detail("⚠️ 编辑提交任务消息失败", exc_info=True)
            mid = 0

    if not mid:
        processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
        mid = int(processing or 0)

    # Guard against a "stuck" offline flow:
    # - SQLite contention (locked/busy) inside to_thread DB ops
    # - Network / SDK stalls
    # Ensure the user never gets stuck on the placeholder "正在提交…" message.
    try:
        # Default 30s; can be overridden via env CLOUD115_OFFLINE_FLOW_TIMEOUT
        try:
            s = get_settings()
            flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 30.0) or 30.0)
        except (ValueError, TypeError, AttributeError):
            biz.detail("⚠️ 获取离线任务超时配置失败", exc_info=True)
            flow_timeout = 30.0
        msgs = await asyncio.wait_for(
            c115.handle_cloud115_offline(chat_id=chat_id, urls=urls, wp_path_id_override=None, user_id=user_id),
            timeout=flow_timeout if flow_timeout and flow_timeout > 0 else None,
        )
    except asyncio.TimeoutError:
        msgs = [TgOutMessage.plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
    except Exception as e:
        # Best-effort: surface error to user instead of silently hanging.
        biz.fail("❌ 提交离线任务失败", exc_info=True)
        metrics.inc("cloud115_offline_error")
        try:
            reason = str(e).strip() or type(e).__name__
        except (ValueError, TypeError, AttributeError):
            reason = type(e).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
        msgs = [TgOutMessage.plain(f"❌ 提交离线任务失败：{reason}")]

    if not msgs:
        # Never leave placeholder message unedited.
        msgs = [TgOutMessage.plain("ℹ️ 已处理（无回执输出）")]

    if mid and msgs:
        first, rest = msgs[0], msgs[1:]
        if first.reply_markup:
            await tg_edit_message_kb(chat_id, mid, first.text, reply_markup=first.reply_markup)
        else:
            await tg_edit_message(chat_id, mid, first.text)
        msgs = rest

    for m in (msgs or []):
        await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)

async def process_update(update: Dict[str, Any]) -> None:
    """Telegram webhook/polling entry."""
    await asyncio.to_thread(init_db)

    if not isinstance(update, dict):
        return

    update_id = str(update.get("update_id") or "").strip()
    trace_id = f"tg{update_id}" if update_id else uuid.uuid4().hex[:12]
    _log_pfx = build_log_prefix(update_id=update_id, chat_id=None, user_id=None)

    # Treat TG inbound as a user flow: enable biz-style coloring + trace correlation.
    with set_trace_id_global(trace_id), set_kind_global("user"):
        with biz.entry(
            domain="TG",
            action="update",
            group_title="TG update",
            update_id=update_id or None,
            trace_id=trace_id,
        ):
            await _process_update_inner(update=update, _log_pfx=_log_pfx, update_id=update_id, trace_id=trace_id)


async def _process_update_inner(*, update: Dict[str, Any], _log_pfx: str, update_id: str, trace_id: str) -> None:
    # 1) CallbackQuery
    cb = update.get("callback_query")
    if isinstance(cb, dict):
        try:
            biz.step("Telegram 回调查询", tg_update_id=update_id or None)
        except (RuntimeError, ValueError) as e:
            biz.detail(f"记录回调步骤失败（已忽略） - 原因={type(e).__name__}")
        qid = str(cb.get("id") or "")
        msg0 = cb.get("message")
        if not isinstance(msg0, dict):
            # Inline-mode callbacks may not carry a full message object. We don't support inline message callbacks yet,
            # but we should fail gracefully instead of crashing.
            if qid:
                try:
                    if str(cb.get("inline_message_id") or "").strip():
                        await tg_answer_callback(qid, "暂不支持 inline 回调")
                    else:
                        await tg_answer_callback(qid, "无效操作")
                except (httpx.HTTPError, asyncio.TimeoutError, OSError):
                    biz.detail("⚠️ 回复回调查询失败", exc_info=True)
            return
        chat0 = (msg0.get("chat") or {})
        chat_type = str((chat0.get("type") or "")).lower()
        user0 = cb.get("from") or {}
        user_id0 = int(user0.get("id") or 0) if isinstance(user0, dict) else 0

        ok, _allowed_ids = _is_authorized(user_id=user_id0, chat_type=chat_type, chat_id=int(chat0.get("id") or 0))
        if not ok:
            if qid:
                try:
                    await tg_answer_callback(qid, "未授权或入站已关闭")
                except (httpx.HTTPError, asyncio.TimeoutError, OSError):
                    biz.detail("⚠️ 回复未授权回调失败", exc_info=True)
            return

        data = str(cb.get("data") or "")
        max_len = _tg_audit_max_len()

        # 入站回调日志（人话 + 语义化 + 脱敏）：只记录“做了什么”，不落 cb_data 明文。
        try:
            cb_meta = _tg_audit_cb_meta(data)
            action = _tg_semantic_action_from_callback(data=data, cb_meta=cb_meta, matched_route=None)
            biz.detail(
                "收到 Telegram 回调",
                stage="tg_inbound",
                chat_id=int(chat0.get("id") or 0) if isinstance(chat0, dict) else None,
                user_id=user_id0,
                chat_type=chat_type,
                action=action,
                cb_prefix=cb_meta.get("cb_prefix"),
                cb_kind=cb_meta.get("cb_kind"),
                cb_len=cb_meta.get("cb_len"),
                cb_hash=cb_meta.get("cb_hash"),
            )
            biz.ok(
                f"🖱️ TG 操作：{action}",
                stage="tg_audit",
                event="tg_cb_in",
                update_id=update_id or None,
                callback_id=qid or None,
                chat_id=int(chat0.get("id") or 0) if isinstance(chat0, dict) else None,
                user_id=user_id0 or None,
                chat_type=chat_type,
                message_id=int((msg0.get("message_id") or 0) or 0) or None,
                action=action,
                cb_prefix=cb_meta.get("cb_prefix"),
                cb_kind=cb_meta.get("cb_kind"),
                cb_len=cb_meta.get("cb_len"),
                cb_hash=cb_meta.get("cb_hash"),
            )
        except Exception as e:
            biz.detail("ignored exception in _get_cb_routes", exc_info=True)
            pass
        ctx = UpdateContext(update_id=str(update.get("update_id") or ""), chat_id=int((chat0.get("id") or 0) or 0), user_id=user_id0, chat_type=chat_type, settings=get_settings())

        try:
            routes = _get_cb_routes()
        except (ImportError, AttributeError, TypeError) as e:
            biz.warning("⚠️ 获取回调路由失败", exc_info=True)
            metrics.inc("tg_callback_route_error")
            routes = []

        # Table-driven callback routing (priority preserved by order)
        matched_route = None
        try:
            cb_data = str(cb.get("data") or "")
            for r in (routes or []):
                try:
                    if r.match(cb_data):
                        matched_route = str(r.name or "unknown")
                        metrics.inc("tg_callback_total", labels={"route": matched_route})
                        break
                except (ValueError, TypeError, AttributeError):
                    biz.detail("⚠️ 回调路由匹配失败", stage="tg_router", exc_info=True)
                    continue
            metrics.inc("tg_updates_total", labels={"type": "callback"})
        except (ValueError, TypeError, AttributeError):
            biz.detail("⚠️ 记录回调指标失败", stage="tg_metrics", exc_info=True)

        if matched_route:
            try:
                cb_meta2 = _tg_audit_cb_meta(data)
                action2 = _tg_semantic_action_from_callback(data=data, cb_meta=cb_meta2, matched_route=matched_route)
                biz.ok(
                    f"✅ TG 按钮已处理：{action2}",
                    stage="tg_audit",
                    event="tg_cb_routed",
                    update_id=update_id or None,
                    route=matched_route,
                    action=action2,
                    cb_prefix=cb_meta2.get("cb_prefix"),
                    cb_kind=cb_meta2.get("cb_kind"),
                    cb_len=cb_meta2.get("cb_len"),
                    cb_hash=cb_meta2.get("cb_hash"),
                )
            except Exception as e:
                biz.detail("ignored exception in _get_cb_routes", exc_info=True)
                pass

        ok = await dispatch_callback(cb, routes, ctx=ctx)
        if not ok:
            # Unknown callback: ignore
            return
        return

    # 2) Message
    try:
        biz.step("Telegram 消息", tg_update_id=update_id or None)
    except (RuntimeError, ValueError) as e:
        biz.detail(f"记录消息步骤失败（已忽略） - 原因={type(e).__name__}")
    try:
        metrics.inc("tg_updates_total", labels={"type": "message"})
    except (ValueError, TypeError, AttributeError):
        biz.detail("⚠️ 记录消息指标失败", exc_info=True)
    # NOTE: edited_message may cause duplicate submissions when users edit a processed message.
    # We ignore edited_message by default, but still allow edited commands (text starts with '/').
    msg = update.get("message")
    if not isinstance(msg, dict):
        em = update.get("edited_message")
        if isinstance(em, dict):
            t0 = em.get("text") or em.get("caption") or ""
            t0 = str(t0 or "").strip()
            if t0.startswith("/"):
                msg = em
        if not isinstance(msg, dict):
            return

    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if chat_id in (None, ""):
        return
    chat_id = int(chat_id)

    user = msg.get("from") or {}
    user_id = int(user.get("id") or 0)
    chat_type = str((chat.get("type") or "")).lower()

    text = msg.get("text") or msg.get("caption") or ""
    text = str(text or "").strip()

    max_len = _tg_audit_max_len()

    # Attach Telegram text_link URLs (entities) so regex-based parsing can see them.
    # This improves share-link recognition for messages where the URL is hidden behind display text.
    try:
        ents = msg.get("entities") if msg.get("text") else msg.get("caption_entities")
        if isinstance(ents, list) and ents:
            for e in ents:
                if not isinstance(e, dict):
                    continue
                if str(e.get("type") or "").strip().lower() == "text_link":
                    u = str(e.get("url") or "").strip()
                    if u and (u not in text):
                        text = (text + " " + u).strip()
    except (KeyError, TypeError, AttributeError):
        biz.detail("⚠️ 提取 text_link 实体失败", exc_info=True)

    # 入站消息日志（人话 + 语义化 + 脱敏）：只记录“做了什么”，不落正文。
    try:
        if text:
            meta = _tg_audit_text_meta(text)
            action = _tg_semantic_action_from_text(meta)
            biz.detail(
                "收到 Telegram 入站消息",
                stage="tg_inbound",
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                action=action,
                input_kind=meta.get("input_kind"),
                input_len=meta.get("input_len"),
                input_hash=meta.get("input_hash"),
                btih=meta.get("btih"),
                domain=meta.get("domain"),
                cmd=meta.get("cmd"),
            )
            biz.ok(
                f"📥 TG 操作：{action}",
                stage="tg_audit",
                event="tg_msg_in",
                update_id=update_id or None,
                message_id=int((msg.get("message_id") or 0) or 0) or None,
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                action=action,
                input_kind=meta.get("input_kind"),
                input_len=meta.get("input_len"),
                input_hash=meta.get("input_hash"),
                btih=meta.get("btih"),
                domain=meta.get("domain"),
                cmd=meta.get("cmd"),
            )
        else:
            keys = [k for k in (msg or {}).keys() if isinstance(k, str)]
            keys_s = ",".join(sorted(keys))
            if len(keys_s) > 160:
                keys_s = keys_s[:160] + "…"
            biz.detail(
                "收到 Telegram 非文本消息",
                stage="tg_inbound",
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                action="发送非文本消息",
                msg_keys=keys_s,
            )
            biz.ok(
                "📥 TG 操作：发送非文本消息",
                stage="tg_audit",
                event="tg_msg_in",
                update_id=update_id or None,
                message_id=int((msg.get("message_id") or 0) or 0) or None,
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                action="发送非文本消息",
                msg_keys=keys_s,
            )
    except Exception as e:
        biz.detail("ignored exception in _get_cb_routes", exc_info=True)
        pass

    if not text:
        return

    # Security: only respond in private chat, and enforce allow-list user IDs.
    s = get_settings()

    if chat_type and chat_type != "private":
        return

    if not bool(getattr(s, "TG_BOT_INBOUND_ENABLED", False)):
        return

    allowed_ids = _normalize_allowed_user_ids(getattr(s, "TG_BOT_ALLOWED_USER_IDS", None))
    if (not allowed_ids) or (user_id not in allowed_ids):
        allow_preview = "(空)" if not allowed_ids else ",".join(str(x) for x in sorted(allowed_ids))
        tip = (
            "🚫 未授权，无法使用机器人入站功能。\n"
            f"你的 TG user_id：{user_id}\n"
            f"当前允许的用户：{allow_preview}\n"
            "请在 UI 管理页 -> Telegram Bot -> 填入 TG_BOT_ALLOWED_USER_IDS 并保存。\n"
            "如需启用/禁用入站，可在 UI 切换 TG_BOT_INBOUND_ENABLED。"
        )
        await tg_send_message(chat_id, tip)
        return

    # Hotlist rule editor: pending text input (keywords/tags/year range)
    try:
        from tg_bot.storage import delete_pending_rule_input, get_pending_rule_input

        pending = get_pending_rule_input(chat_id=chat_id, user_id=user_id)
    except (ImportError, KeyError, TypeError, OSError):
        biz.detail("⚠️ 获取待处理规则输入失败", exc_info=True)
        pending = None

    if pending:
        try:
            from douban_hotlist.store import get_subscription, patch_subscription_filters
            from douban_hotlist.rules import normalize_keywords, read_auto_rules
            from douban_hotlist.utils import canonical_list_url
            from tg_bot.features.hotlist.ui import _owner_chat_id, _render_rules_panel_in_message

            owner_id = int(pending.get("owner_chat_id") or _owner_chat_id(chat_id))
            list_key = str(pending.get("list_key") or "").strip()
            list_url = str(pending.get("list_url") or "").strip() or canonical_list_url(list_key)
            chat_type2 = str(pending.get("chat_type") or chat_type)
            message_id2 = int(pending.get("message_id") or 0)
            token2 = str(pending.get("panel_token") or "").strip()
            field = str(pending.get("field") or "").strip().lower()
            ans = str(text or "").strip()

            # Cancel / clear pending state
            if ans.lower() in ("取消", "cancel", "c", "x"):
                delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
                await tg_send_message(chat_id, "已取消输入")
                if message_id2 and token2 and list_key:
                    await _render_rules_panel_in_message(
                        chat_id=chat_id,
                        user_id=user_id,
                        chat_type=chat_type2,
                        list_key=list_key,
                        list_url=list_url,
                        message_id=message_id2,
                        token=token2,
                        back_token=None,
                        page="main",
                    )
                return

            sub = get_subscription(chat_id=owner_id, list_key=list_key)
            f = (sub or {}).get("filters") if isinstance(sub, dict) else {}
            if not isinstance(f, dict):
                f = {}
            rules = read_auto_rules(f) or {}

            def _append_list(key: str, items: list[str]) -> None:
                cur = [str(x).strip() for x in (rules.get(key) or []) if str(x).strip()]
                seen = {x.lower() for x in cur}
                for it in items:
                    s2 = str(it).strip()
                    if not s2:
                        continue
                    if s2.lower() in seen:
                        continue
                    cur.append(s2)
                    seen.add(s2.lower())
                if cur:
                    rules[key] = cur
                else:
                    rules.pop(key, None)

            def _parse_year_range(s: str) -> tuple[int | None, int | None]:
                ss = str(s or "").strip()
                if not ss or ss.lower() in ("不限", "all", "any", "*", "none", "no"):
                    return None, None
                ss = ss.replace("—", "-").replace("–", "-").replace("~", "-")
                # >= / <=
                if ss.startswith((">=", "≥")):
                    try:
                        return int(re.sub(r"\D+", "", ss)), None
                    except (ValueError, TypeError):
                        biz.detail("⚠️ 解析年份范围失败", exc_info=True)
                        return None, None
                if ss.startswith(("<=", "≤")):
                    try:
                        return None, int(re.sub(r"\D+", "", ss))
                    except (ValueError, TypeError):
                        biz.detail("⚠️ 解析年份范围失败", exc_info=True)
                        return None, None
                # 2020-2024
                if "-" in ss:
                    a, b = ss.split("-", 1)
                    a = re.sub(r"\D+", "", a)
                    b = re.sub(r"\D+", "", b)
                    y1 = int(a) if a else None
                    y2 = int(b) if b else None
                    return y1, y2
                # single year
                try:
                    y = int(re.sub(r"\D+", "", ss))
                    return y, None
                except (ValueError, TypeError):
                    biz.detail("⚠️ 解析单个年份失败", exc_info=True)
                    return None, None

            # Apply
            page = "main"
            if field == "year_range":
                page = "year"
                y1, y2 = _parse_year_range(ans)
                if y1 is None and y2 is None:
                    rules.pop("year_min", None)
                    rules.pop("year_max", None)
                else:
                    if y1 is not None:
                        rules["year_min"] = int(y1)
                    else:
                        rules.pop("year_min", None)
                    if y2 is not None:
                        rules["year_max"] = int(y2)
                    else:
                        rules.pop("year_max", None)
            elif field in ("kw_white", "kw_black", "tag_white", "tag_black"):
                page = "kw" if field.startswith("kw_") else "tag"
                if ans.lower() in ("清空", "clear", "reset"):
                    rules.pop(field, None)
                else:
                    items = normalize_keywords(ans)
                    _append_list(field, items)

            # Persist
            patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": rules})

            delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
            await tg_send_message(chat_id, "✅ 已更新规则")

            if message_id2 and token2 and list_key:
                await _render_rules_panel_in_message(
                    chat_id=chat_id,
                    user_id=user_id,
                    chat_type=chat_type2,
                    list_key=list_key,
                    list_url=list_url,
                    message_id=message_id2,
                    token=token2,
                    back_token=None,
                    page=page,
                )
            return
        except Exception:
            biz.detail("⚠️ 应用待处理榜单规则输入失败", exc_info=True)
            try:
                delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
            except (RuntimeError, ValueError) as e:
                biz.detail(f"删除待处理规则输入失败（已忽略） - chat_id={chat_id}, user_id={user_id}, 原因={type(e).__name__}")
            await tg_send_message(chat_id, "⚠️ 处理失败：请重试（或用 /hotlist_rule 命令设置）")
            return

    parsed = parse_incoming_text(text)
    kind = parsed.get("kind")

    # Commands / text routing (registry-based)
    if kind == "cmd":
        cmd = str(parsed.get("cmd") or "").strip().lstrip("/").lower()
        args = list(parsed.get("args") or [])
        arg_text = str(parsed.get("arg_text") or "")
        # 命令路由日志（INFO）：便于快速确认机器人确实收到了命令并开始处理。
        try:
            biz.step("命令路由", cmd=cmd, args_count=len(args))
        except Exception as e:
            biz.detail("ignored exception in _parse_year_range", exc_info=True)
            pass
            try:
                biz.ok(
                    "➡️ TG 命令输入",
                    stage="tg_audit",
                    update_id=update_id or None,
                    chat_id=chat_id,
                    user_id=user_id,
                    cmd=cmd,
                    arg_text=_tg_audit_trim(arg_text, max_len),
                    raw=_tg_audit_trim(text, max_len),
                )
            except Exception as e:
                biz.detail("ignored exception in _parse_year_range", exc_info=True)
                pass
        try:
            metrics.inc("tg_command_total", labels={"cmd": cmd})
        except (ValueError, TypeError, AttributeError):
            biz.detail("⚠️ 记录命令指标失败", exc_info=True)
        await handle_command(chat_id=chat_id, user_id=user_id, chat_type=chat_type, cmd=cmd, args=args, arg_text=arg_text)
        return

    # Non-command text kinds
    # 文本路由日志（INFO）：记录解析后的文本类型（例如 share/url/magnet/hotlist/...）。
    try:
        biz.step("文本路由", text_kind=str(kind or "unknown"))
    except Exception as e:
        biz.detail("ignored exception in _parse_year_range", exc_info=True)
        pass
        try:
            biz.ok(
                "➡️ TG 文本输入",
                stage="tg_audit",
                update_id=update_id or None,
                chat_id=chat_id,
                user_id=user_id,
                text_kind=str(kind or "unknown"),
                raw=_tg_audit_trim(text, max_len),
            )
        except Exception as e:
            biz.detail("ignored exception in _parse_year_range", exc_info=True)
            pass
    await handle_text(chat_id=chat_id, user_id=user_id, chat_type=chat_type, parsed=parsed)
    return
