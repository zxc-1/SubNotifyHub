from __future__ import annotations

import hashlib
import re
from importlib import import_module
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from core.logging import get_biz_logger
from tg_bot.common.session_manager import SESSION_MANAGER

from .extract import (
    _MAGNET_BTIH_RE,
    _canonical_ed2k,
    _extract_magnet_btih,
    _short_hash,
)

biz = get_biz_logger(__name__)

# ----------------------------------------------------------------------------
# Offline receipt templates (universal)
# ----------------------------------------------------------------------------


def _copy_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.C115_COPY)


# Legacy placeholder kept for backward compatibility; real storage lives in SessionManager.
COPY_MAP: Dict[str, Dict[str, Any]] = {}


COPY_LINK_TTL_SEC = 24 * 60 * 60


def _register_copy_link(url: str, chat_id: int, user_id: int) -> str:
    u = (url or "").strip()
    base = f"{chat_id}:{user_id}:{u}".encode("utf-8", errors="ignore")
    key = hashlib.sha1(base).hexdigest()[:10]
    # Store in unified session manager (fixed TTL).
    SESSION_MANAGER.create(
        "115copy",
        token=key,
        chat_id=int(chat_id or 0),
        user_id=int(user_id or 0),
        message_id=0,
        data={"url": u},
        # 回执过很久还会有人回来复制：一天内都能用（每条只存一个链接，过期的由会话清理收走）
        ttl_sec=COPY_LINK_TTL_SEC,
        sliding=False,
    )
    return key


def _copy_link_kb(
    url: str,
    chat_id: int,
    user_id: int,
    *,
    extra_rows: Optional[List[List[Dict[str, str]]]] = None,
) -> Dict[str, Any]:
    key = _register_copy_link(url, chat_id, user_id)
    rows: List[List[Dict[str, str]]] = []
    if extra_rows:
        rows.extend(extra_rows)
    rows.append([{"text": "🔗 复制链接", "callback_data": f"{_copy_cb_prefix()}{key}"}])
    return {"inline_keyboard": rows}


def _human_bytes(n: int) -> str:
    """Human-readable bytes (base 1024)."""
    try:
        n = int(n)
    except (ValueError, TypeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：字节数转换失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", input=n, 原因=type(e).__name__
        )
        return ""
    if n < 0:
        return ""
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    v = float(n)
    i = 0
    while v >= 1024.0 and i < len(units) - 1:
        v /= 1024.0
        i += 1
    if i >= 3:  # GB+
        return f"{v:.2f}{units[i]}"
    if i == 2:  # MB
        return f"{v:.1f}{units[i]}"
    if i == 1:  # KB
        return f"{v:.0f}{units[i]}"
    return f"{int(v)}{units[i]}"


def _source_label_simple(chat_id: int, user_id: int) -> str:
    if int(chat_id or 0) < 0:
        return f"TG群({chat_id})/uid={user_id}"
    return f"TG私聊(uid={user_id})"


def _url_hint(url: str) -> str:
    try:
        parsed = urlparse(url)
        hint = f"{parsed.netloc}{parsed.path or '/'}"
    except ValueError as e:
        biz.detail(
            "ℹ️ URL 解析失败：无法从 URL 中提取主机名和路径。可能原因：URL 格式不符合标准或包含特殊字符。影响：将显示完整 URL，不影响功能",
            url=url[:50],
            reason=type(e).__name__,
        )
        return ""
    if len(hint) > 80:
        return hint[:78] + "…"
    return hint


def _parse_ed2k_meta(url: str) -> tuple[str, Optional[int]]:
    _can, key, _flags = _canonical_ed2k(url)
    hh = ""
    ss = ""
    if key and key.startswith("ed2k:"):
        parts = key.split(":")
        if len(parts) >= 3:
            hh = parts[1]
            ss = parts[2]
    size_bytes: Optional[int] = None
    if ss:
        try:
            size_bytes = int(ss)
        except (TypeError, ValueError) as e:
            biz.detail(
                "ℹ️ ED2K 文件大小解析失败：无法将大小字符串转换为字节数。"
                "可能原因：ED2K 链接格式异常或大小字段缺失。"
                "影响：该文件将不显示大小信息，不影响其他功能",
                size_str=ss,
                reason=type(e).__name__,
            )
    return (_short_hash(hh, head=8, tail=6) if hh else "—"), size_bytes


def _resolve_receipt_meta(url: str) -> tuple[str, str, Optional[int], str]:
    low = url.lower()
    if low.startswith("magnet:") or bool(_MAGNET_BTIH_RE.search(url)):
        btih = _extract_magnet_btih(url)
        return "MAGNET", (_short_hash(btih, head=8, tail=6) if btih else "—"), None, ""
    if low.startswith("ed2k://"):
        key_short, size_bytes = _parse_ed2k_meta(url)
        return "ED2K", key_short, size_bytes, ""
    if low.startswith(("http://", "https://", "ftp://")):
        return "URL", "—", None, _url_hint(url)
    return "LINK", "—", None, ""


def _clean_receipt_title(title: str, title_or_guess: str) -> str:
    def _clean_line(text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "")).strip()

    line = _clean_line(title) or _clean_line(title_or_guess) or "（未命名）"
    if len(line) > 180:
        return line[:179] + "…"
    return line


def _render_magnet_receipt_card(
    *,
    top1: str,
    top2: str,
    title: str,
    title_or_guess: str,
    url: str,
    chat_id: int,
    user_id: int,
    dedup_text: str,
) -> str:
    """Universal offline receipt card (trimmed). Historical name kept."""

    def _clean_line(text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "")).strip()

    url = (url or "").strip()
    kind, key_short, size_bytes, url_hint = _resolve_receipt_meta(url)
    src = _source_label_simple(chat_id, user_id)
    tline = _clean_receipt_title(title, title_or_guess)

    lines: List[str] = []
    if top1:
        lines.append(_clean_line(top1))
    if top2:
        lines.append(_clean_line(top2))

    lines.append(f"🎬 标题：{tline}")
    lines.append(f"🧩 类型：{kind}")

    if kind in ("MAGNET", "ED2K"):
        lines.append(f"🔑 校验：{key_short}")

    if kind == "ED2K" and size_bytes is not None:
        hb = _human_bytes(size_bytes)
        if hb:
            lines.append(f"📦 大小：{hb}（{size_bytes}）")
        else:
            lines.append(f"📦 大小：{size_bytes}")

    if kind == "URL" and url_hint:
        lines.append(f"🌐 URL：{url_hint}")

    lines.append(f"👤 来源：{src}")
    lines.append(f"🧹 去重：{dedup_text}")
    return "\n".join([x for x in lines if x]).strip()


# Legacy names re-exported by cloud115_flow
_COPY_MAP = COPY_MAP


def __getattr__(name: str):
    if name in {"COPY_CB_PREFIX", "_COPY_CB_PREFIX"}:
        return _copy_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"COPY_CB_PREFIX", "_COPY_CB_PREFIX"})
