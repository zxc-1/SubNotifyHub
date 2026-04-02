from __future__ import annotations

import asyncio
import hashlib
import importlib
import re
import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from core.logging import get_biz_logger
from core.logging import set_kind as set_kind_global
from core.logging import set_trace_id as set_trace_id_global
from core.metrics import metrics
from ports.settings_provider import get_settings
from ports.tg_bot_api import (
    tg_call_json,
    tg_edit_message,
    tg_edit_message_kb,
    tg_send_message_ret,
)

if TYPE_CHECKING:
    from tg_bot.common.context import UpdateContext

biz = get_biz_logger(__name__)


def _share_feature_module():
    return importlib.import_module("tg_bot.features.share")


def _cloud115_feature_module():
    return importlib.import_module("tg_bot.features.cloud115")


def _storage_module():
    return importlib.import_module("tg_bot.storage")


def _context_module():
    return importlib.import_module("tg_bot.common.context")


def _log_ctx_module():
    return importlib.import_module("tg_bot.common.log_ctx")


def _outmsg_module():
    return importlib.import_module("tg_bot.common.outmsg")


def _session_manager_module():
    return importlib.import_module("tg_bot.common.session_manager")


def _dispatch_callback_module():
    return importlib.import_module("tg_bot.app.dispatch_callback")


def _dispatch_message_module():
    return importlib.import_module("tg_bot.app.dispatch_message")


def _dispatch_text_enrichment_module():
    return importlib.import_module("tg_bot.app.dispatch_text_enrichment")


def _dispatcher_cb_routes_module():
    return importlib.import_module("tg_bot.app.dispatcher_cb_routes")


async def process_callback_update(*args, **kwargs):
    return await _dispatch_callback_module().process_callback_update(*args, **kwargs)


async def process_message_update(*args, **kwargs):
    return await _dispatch_message_module().process_message_update(*args, **kwargs)


def build_callback_routes():
    return _dispatcher_cb_routes_module().build_callback_routes()


def extract_inline_keyboard_urls(msg: dict) -> list[str]:
    return _dispatch_text_enrichment_module().extract_inline_keyboard_urls(msg)


def build_log_prefix(*args, **kwargs):
    return _log_ctx_module().build_log_prefix(*args, **kwargs)


def get_lixian_dir_pick_mode(user_id: int):
    return _storage_module().get_lixian_dir_pick_mode(user_id)


def init_db():
    return _storage_module().init_db()


def _session_manager():
    sentinel = object()
    override = globals().get("SESSION_MANAGER", sentinel)
    if override is not sentinel:
        return override
    return _session_manager_module().SESSION_MANAGER


def _update_context_cls():
    sentinel = object()
    override = globals().get("UpdateContext", sentinel)
    if override is not sentinel:
        return override
    return _context_module().UpdateContext


def _outmsg_cls():
    sentinel = object()
    override = globals().get("TgOutMessage", sentinel)
    if override is not sentinel:
        return override
    return _outmsg_module().TgOutMessage


def __getattr__(name: str):
    if name == "SESSION_MANAGER":
        return _session_manager()
    if name == "UpdateContext":
        return _update_context_cls()
    if name == "TgOutMessage":
        return _outmsg_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"SESSION_MANAGER", "TgOutMessage", "UpdateContext"})


def _decode_text_bytes(data: bytes) -> str | None:
    """Decode common text encodings for user-uploaded files.

    We keep it simple and robust: utf-8 (with BOM), utf-16, gb18030.
    """

    b = data or b""
    for enc in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
        except Exception:
            # Unexpected decode issue; treat as non-text.
            return None
    return None


async def _download_tg_file_bytes(*, file_id: str) -> bytes | None:
    """Download Telegram document bytes via getFile + /file/bot... endpoint."""

    fid = str(file_id or "").strip()
    if not fid:
        return None

    try:
        resp = await tg_call_json("getFile", json_payload={"file_id": fid})
    except Exception:
        biz.warn(
            "⚠️ 获取 Telegram 文件信息失败：无法调用 getFile。"
            "可能原因：网络异常、Token 无效或 Telegram 限流。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件ID=fid[:12] + "…" if len(fid) > 12 else fid,
            exc_info=True,
        )
        return None

    file_path = ""
    try:
        if isinstance(resp, dict):
            r = resp.get("result")
            if isinstance(r, dict):
                file_path = str(r.get("file_path") or "").strip()
    except Exception:
        file_path = ""

    if not file_path:
        biz.warn(
            "⚠️ 获取 Telegram 文件路径失败：getFile 返回缺少 file_path。"
            "可能原因：Telegram API 异常或文件已过期。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件ID=fid[:12] + "…" if len(fid) > 12 else fid,
        )
        return None

    # Build download URL: {TELEGRAM_API}/file/bot{token}/{file_path}
    try:
        from settings.urls import URLCategory, get_url

        base = str(get_url(URLCategory.TELEGRAM_API) or "https://api.telegram.org").rstrip("/")
    except Exception:
        base = "https://api.telegram.org"

    tok = str(getattr(get_settings(), "TG_BOT_TOKEN", "") or "").strip()
    if not tok:
        biz.warn(
            "⚠️ 无法下载 Telegram 文件：未配置 TG_BOT_TOKEN。"
            "可能原因：环境变量缺失或配置未加载。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        )
        return None

    url = f"{base}/file/bot{tok}/{file_path.lstrip('/')}"
    try:
        from core.http import get_http_client

        client = await get_http_client()
        r2 = await client.get(url)
        r2.raise_for_status()
        return bytes(r2.content or b"")
    except Exception:
        biz.warn(
            "⚠️ 下载 Telegram 文件失败：无法从 Telegram 文件服务器获取内容。"
            "可能原因：网络不可达、代理问题或 Telegram 限流。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            地址=url[:120] + "…" if len(url) > 120 else url,
            exc_info=True,
        )
        return None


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
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：_tg_audit_max_len 内部发生异常，"
            "已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:_tg_audit_max_len",
            site="_tg_audit_max_len",
            exc_info=True,
        )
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
    for pref in (
        "tgm:",
        "tgp:",
        "acc:",
        "tgh:",
        "115qr:",
        "115qrs:",
        "115dir:",
        "115offdir:",
        "115file:",
        "115dup:",
        "115copy:",
        "job:",
        "dbl:",
    ):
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
        rest.split(":", 1)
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


# Lazily build ordered callback route table (order defines priority).
# Avoid heavy import-time side effects (settings load/validation) during unit tests or tooling.
_CB_ROUTES = None


def _get_cb_routes():
    global _CB_ROUTES
    if _CB_ROUTES is None:
        _CB_ROUTES = build_callback_routes()
    return _CB_ROUTES


def _extract_inline_keyboard_urls(msg: dict) -> list[str]:
    return extract_inline_keyboard_urls(msg)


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
    share_feature = _share_feature_module()
    for share_url in share_urls or []:
        share_url = str(share_url or "").strip()
        if not share_url:
            continue

        try:
            if tmdb_id:
                season_i: Optional[int] = None
                if season is not None:
                    try:
                        season_i = int(season)
                    except (ValueError, TypeError) as e:
                        biz.warn_once("⚠️ 解析季数失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                        season_i = None

                reply_raw = await share_feature.handle_share_link(
                    chat_id,
                    int(tmdb_id),
                    share_url,
                    season=season_i,
                    media_type=("tv" if season_i is not None else None),
                )
                await tg_send_message_ret(chat_id, reply_raw.text, reply_markup=reply_raw.reply_markup)
                continue

            await share_feature.handle_share_without_tmdb(
                chat_id=chat_id,
                user_id=user_id,
                share_url=share_url,
                hint_text=hint_text,
                season_hint=(int(season) if season is not None else None),
            )
        except Exception as e:
            # Avoid silent "hang" (progress message without a final response) if resolver crashes.
            biz.fail("❌ 分享处理流程崩溃：分享解析/识别流程发生未捕获异常，已向用户返回失败提示。建议查看 traceback 并用同一条消息复现。", exc_info=True)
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
    cloud115_feature = _cloud115_feature_module()

    # Mode 0: forced override (dir=...)
    if wp_path_id_override:
        # Use the existing message as the processing placeholder when provided.
        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
            except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
                biz.warn_once("⚠️ 编辑离线任务消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
            mid = int(processing or 0)

        # Same guard as default mode: never hang forever on placeholder.
        try:
            try:
                s = get_settings()
                flow_timeout = float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 30.0) or 30.0)
            except (ValueError, TypeError, AttributeError) as e:
                biz.warn_once("⚠️ 获取离线任务超时配置失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                flow_timeout = 30.0
            msgs = await asyncio.wait_for(
                cloud115_feature.handle_cloud115_offline(
                    chat_id=chat_id,
                    urls=urls,
                    wp_path_id_override=wp_path_id_override,
                    user_id=user_id,
                ),
                timeout=flow_timeout if flow_timeout and flow_timeout > 0 else None,
            )
        except asyncio.TimeoutError:
            msgs = [_outmsg_cls().plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
        except Exception as e:
            # Unknown error: do not leak raw Python exception text to users.
            biz.fail(
                "❌ 提交离线任务失败：发生未预期异常（任务可能已部分提交到 115）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                exc_info=True,
            )
            metrics.inc("cloud115_offline_error")

            try:
                reason = str(e).strip()
            except (ValueError, TypeError, AttributeError):
                reason = ""

            internal_markers = ("Traceback", "too many values to unpack", "AssertionError", "KeyError")
            if (not reason) or any(m in reason for m in internal_markers):
                msgs = [
                    _outmsg_cls().plain(
                        "❌ 离线任务处理失败：内部错误（已记录日志）。\n"
                        "可能影响：部分任务可能已提交到 115。\n"
                        "建议：请先用 /queue 查看离线队列；如需排查请联系管理员并提供发生时间与截图。"
                    )
                ]
            else:
                if len(reason) > 180:
                    reason = reason[:178] + "…"
                msgs = [_outmsg_cls().plain(f"❌ 提交离线任务失败：{reason}")]

        if not msgs:
            msgs = [_outmsg_cls().plain("ℹ️ 已处理（无回执输出）")]
        if mid and msgs:
            first, rest = msgs[0], msgs[1:]
            if first.reply_markup:
                await tg_edit_message_kb(chat_id, mid, first.text, reply_markup=first.reply_markup)
            else:
                await tg_edit_message(chat_id, mid, first.text)
            msgs = rest
        for m in msgs or []:
            await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)
        return

    # Mode 1: ask directory every time
    try:
        ask_each = await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == "ask"
    except (ValueError, TypeError, KeyError, OSError) as e:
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
            await cloud115_feature.start_offdir_picker(
                chat_id=chat_id,
                user_id=user_id,
                urls=urls,
                edit_message_id=int(it0.message_id),
            )
            return

        mid = int(edit_message_id or 0)
        if mid:
            try:
                await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
            except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
                biz.warn_once("⚠️ 编辑加载目录消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                mid = 0
        if not mid:
            processing = await tg_send_message_ret(chat_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
            mid = int(processing or 0)
        await cloud115_feature.start_offdir_picker(
            chat_id=chat_id,
            user_id=user_id,
            urls=urls,
            edit_message_id=(mid or None),
        )
        return

    # Default: submit to current configured directory
    mid = int(edit_message_id or 0)
    if mid:
        try:
            await tg_edit_message(chat_id, mid, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
        except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
            biz.warn_once("⚠️ 编辑提交任务消息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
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
        except (ValueError, TypeError, AttributeError) as e:
            biz.warn_once("⚠️ 获取离线任务超时配置失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            flow_timeout = 30.0
        msgs = await asyncio.wait_for(
            cloud115_feature.handle_cloud115_offline(
                chat_id=chat_id,
                urls=urls,
                wp_path_id_override=None,
                user_id=user_id,
            ),
            timeout=flow_timeout if flow_timeout and flow_timeout > 0 else None,
        )
    except asyncio.TimeoutError:
        msgs = [_outmsg_cls().plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
    except Exception as e:
        # Best-effort: surface error to user instead of silently hanging.
        # Never leak raw Python exception text to users for internal bugs.
        biz.fail(
            "❌ 提交离线任务失败：发生未预期异常（任务可能已部分提交到 115）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            exc_info=True,
        )
        metrics.inc("cloud115_offline_error")

        try:
            reason = str(e).strip()
        except (ValueError, TypeError, AttributeError):
            reason = ""

        internal_markers = ("Traceback", "too many values to unpack", "AssertionError", "KeyError")
        if (not reason) or any(m in reason for m in internal_markers):
            msgs = [
                _outmsg_cls().plain(
                    "❌ 离线任务处理失败：内部错误（已记录日志）。\n"
                    "可能影响：部分任务可能已提交到 115。\n"
                    "建议：请先用 /queue 查看离线队列；如需排查请联系管理员并提供发生时间与截图。"
                )
            ]
        else:
            if len(reason) > 180:
                reason = reason[:178] + "…"
            msgs = [_outmsg_cls().plain(f"❌ 提交离线任务失败：{reason}")]

    if not msgs:
        # Never leave placeholder message unedited.
        msgs = [_outmsg_cls().plain("ℹ️ 已处理（无回执输出）")]

    if mid and msgs:
        first, rest = msgs[0], msgs[1:]
        if first.reply_markup:
            await tg_edit_message_kb(chat_id, mid, first.text, reply_markup=first.reply_markup)
        else:
            await tg_edit_message(chat_id, mid, first.text)
        msgs = rest

    for m in msgs or []:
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
            domain="TG机器人",
            action="更新",
            group_title="TG 更新",
            update_id=update_id or None,
            trace_id=trace_id,
        ):
            await _process_update_inner(update=update, _log_pfx=_log_pfx, update_id=update_id, trace_id=trace_id)


def _build_update_context(*, update: Dict[str, Any], update_id: str) -> UpdateContext:
    chat_id: int | None = None
    user_id: int | None = None
    chat_type: str | None = None

    cb = update.get("callback_query")
    if isinstance(cb, dict) and isinstance(cb.get("message"), dict):
        message = cb.get("message") or {}
        chat = message.get("chat") or {}
        user = cb.get("from") or {}
        chat_id = int(chat.get("id") or 0) or None
        user_id = int(user.get("id") or 0) or None
        raw_chat_type = str(chat.get("type") or "").lower()
        chat_type = raw_chat_type or None
    else:
        msg = update.get("message")
        if not isinstance(msg, dict):
            edited = update.get("edited_message")
            msg = edited if isinstance(edited, dict) else None
        if isinstance(msg, dict):
            chat = msg.get("chat") or {}
            user = msg.get("from") or {}
            chat_id = int(chat.get("id") or 0) or None
            user_id = int(user.get("id") or 0) or None
            raw_chat_type = str(chat.get("type") or "").lower()
            chat_type = raw_chat_type or None

    return _update_context_cls()(
        update_id=str(update.get("update_id") or update_id or ""),
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        settings=get_settings(),
    )


async def _process_update_inner(*, update: Dict[str, Any], _log_pfx: str, update_id: str, trace_id: str) -> None:
    ctx = _build_update_context(update=update, update_id=update_id)
    if isinstance(update.get("callback_query"), dict):
        await process_callback_update(update=update, ctx=ctx, get_cb_routes=_get_cb_routes)
        return
    await process_message_update(update=update, ctx=ctx)
