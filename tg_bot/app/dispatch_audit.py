from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlparse

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)

_MAGNET_BTIH_RE = re.compile(r"(?i)magnet:\?xt=urn:btih:([a-z0-9]{16,64})")
_URL_RE = re.compile(r"(?i)\bhttps?://\S+")
_ED2K_RE = re.compile(r"(?i)\bed2k://")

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


def tg_audit_max_len() -> int:
    try:
        settings = get_settings()
        raw = getattr(settings, "TG_BOT_AUDIT_MAX_LEN", 2000)
        try:
            max_len = int(raw) if raw is not None else 2000
        except (TypeError, ValueError):
            max_len = 2000
        return max(120, max_len)
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：_tg_audit_max_len 内部发生异常，"
            "已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:_tg_audit_max_len",
            site="_tg_audit_max_len",
            exc_info=True,
        )
        return 2000


def tg_audit_trim(text: str, max_len: int) -> str:
    normalized = str(text or "").replace("\r", "").rstrip("\n")
    if max_len and len(normalized) > max_len:
        return normalized[: max(0, max_len - 1)] + "…"
    return normalized


def _tg_audit_hash(text: str) -> str:
    raw = str(text or "")
    if not raw:
        return ""
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def tg_audit_cb_meta(data: str) -> dict[str, Any]:
    value = str(data or "")
    meta: dict[str, Any] = {
        "cb_len": len(value),
        "cb_hash": _tg_audit_hash(value) if value else "",
        "cb_prefix": None,
        "cb_kind": None,
    }
    if not value:
        return meta
    for prefix in ("tgm:", "tgp:", "acc:", "tgh:", "115qr:", "115qrs:", "115dir:", "115offdir:", "115file:", "115dup:", "115copy:", "job:", "dbl:"):
        if value.startswith(prefix):
            meta["cb_prefix"] = prefix
            break
    if not meta["cb_prefix"]:
        meta["cb_prefix"] = (value.split(":", 1)[0].strip() + ":") if ":" in value else None
    kind = value.split(":", 1)[0].strip()
    if kind:
        meta["cb_kind"] = kind[:40]
    return meta


def tg_audit_text_meta(text: str) -> dict[str, Any]:
    value = str(text or "").strip()
    meta: dict[str, Any] = {
        "input_len": len(value),
        "input_hash": _tg_audit_hash(value) if value else "",
        "input_kind": "empty" if not value else "text",
        "btih": None,
        "domain": None,
        "cmd": None,
    }
    if not value:
        return meta
    magnet = _MAGNET_BTIH_RE.search(value)
    if magnet:
        meta["input_kind"] = "magnet"
        meta["btih"] = (magnet.group(1) or "")[:16]
        return meta
    if _ED2K_RE.search(value):
        meta["input_kind"] = "ed2k"
        return meta
    url_match = _URL_RE.search(value)
    if url_match:
        meta["input_kind"] = "url"
        try:
            meta["domain"] = (urlparse(url_match.group(0) or "").netloc or "").lower() or None
        except Exception:
            meta["domain"] = None
        return meta
    if value.startswith("/"):
        meta["input_kind"] = "command"
        cmd = value.split()[0].lstrip("/").strip().lower()
        meta["cmd"] = cmd[:32] if cmd else None
        return meta
    return meta


def semantic_action_from_text(meta: dict[str, Any]) -> str:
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


def _menu_callback_action(value: str) -> str:
    rest = value[len("tgm:") :]
    parts = rest.split(":")
    normalized = f"{parts[0]}:{parts[1]}" if len(parts) >= 2 else rest.strip()
    return _MENU_ACTION_MAP.get(normalized, "菜单操作")


def _semantic_action_from_prefix(*, value: str, prefix: Any) -> str | None:
    if prefix == "tgm:":
        return _menu_callback_action(value)
    if prefix == "tgp:":
        return "选择项"
    if prefix == "acc:":
        return "账号操作"
    if prefix in ("115dir:", "115offdir:"):
        return "选择 115 目录"
    if prefix in ("115qr:", "115qrs:"):
        return "115 扫码登录"
    if prefix == "115dup:":
        return "115 去重操作"
    if prefix == "dbl:":
        return "热榜订阅操作"
    return None


def _semantic_action_from_route(route_name: str) -> str | None:
    if not route_name:
        return None
    if "hotlist" in route_name or "douban" in route_name:
        return "热榜订阅操作"
    if "lixian" in route_name or "offline" in route_name:
        return "离线下载操作"
    if "share" in route_name or "link" in route_name:
        return "分享链接操作"
    if "account" in route_name or "acc" in route_name:
        return "账号操作"
    if "settings" in route_name or "config" in route_name:
        return "设置操作"
    if "dir" in route_name and ("pick" in route_name or "choose" in route_name):
        return "选择目录"
    return None


def semantic_action_from_callback(*, data: str, cb_meta: dict[str, Any], matched_route: str | None = None) -> str:
    value = str(data or "")
    prefix = cb_meta.get("cb_prefix")
    action = _semantic_action_from_prefix(value=value, prefix=prefix)
    if action:
        return action

    route_name = str(matched_route or "").lower()
    action = _semantic_action_from_route(route_name)
    if action:
        return action
    return "按钮操作"


def emit_callback_audit_logs(*, cb: dict[str, Any], update_id: str, matched_route: str | None) -> None:
    data = str(cb.get("data") or "")
    message = cb.get("message") or {}
    chat = message.get("chat") or {}
    user = cb.get("from") or {}
    qid = str(cb.get("id") or "")
    chat_type = str((chat.get("type") or "")).lower()
    user_id = int(user.get("id") or 0) if isinstance(user, dict) else 0

    cb_meta = tg_audit_cb_meta(data)
    action = semantic_action_from_callback(data=data, cb_meta=cb_meta, matched_route=None)
    biz.detail(
        "收到 Telegram 回调",
        stage="tg_inbound",
        chat_id=int(chat.get("id") or 0) if isinstance(chat, dict) else None,
        user_id=user_id,
        chat_type=chat_type,
        action=action,
        cb_prefix=cb_meta.get("cb_prefix"),
        cb_kind=cb_meta.get("cb_kind"),
        cb_len=cb_meta.get("cb_len"),
        cb_hash=cb_meta.get("cb_hash"),
    )
    biz.ok(
        f"🖱️ TG 操作：{action}。无需操作。",
        stage="tg_audit",
        event="tg_cb_in",
        update_id=update_id or None,
        callback_id=qid or None,
        chat_id=int(chat.get("id") or 0) if isinstance(chat, dict) else None,
        user_id=user_id or None,
        chat_type=chat_type,
        message_id=int((message.get("message_id") or 0) or 0) or None,
        action=action,
        cb_prefix=cb_meta.get("cb_prefix"),
        cb_kind=cb_meta.get("cb_kind"),
        cb_len=cb_meta.get("cb_len"),
        cb_hash=cb_meta.get("cb_hash"),
    )
    if matched_route:
        action2 = semantic_action_from_callback(data=data, cb_meta=cb_meta, matched_route=matched_route)
        biz.ok(
            f"✅ TG 按钮已处理：{action2}。无需操作。",
            stage="tg_audit",
            event="tg_cb_routed",
            update_id=update_id or None,
            route=matched_route,
            action=action2,
            cb_prefix=cb_meta.get("cb_prefix"),
            cb_kind=cb_meta.get("cb_kind"),
            cb_len=cb_meta.get("cb_len"),
            cb_hash=cb_meta.get("cb_hash"),
        )


def emit_message_audit_logs(*, msg: dict[str, Any], text: str, chat_id: int, user_id: int, chat_type: str, update_id: str) -> None:
    if text:
        meta = tg_audit_text_meta(text)
        action = semantic_action_from_text(meta)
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
        return

    keys = list((msg or {}).keys())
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


__all__ = [
    "emit_callback_audit_logs",
    "emit_message_audit_logs",
    "semantic_action_from_callback",
    "semantic_action_from_text",
    "tg_audit_cb_meta",
    "tg_audit_max_len",
    "tg_audit_text_meta",
    "tg_audit_trim",
]
