from __future__ import annotations

from tg_bot.callbacks.prefixes import CBPrefix

import hashlib
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from core.logging import get_biz_logger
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

COPY_CB_PREFIX = CBPrefix.C115_COPY

from tg_bot.common.session_manager import SESSION_MANAGER

# Legacy placeholder kept for backward compatibility; real storage lives in SessionManager.
COPY_MAP: Dict[str, Dict[str, Any]] = {}


def _register_copy_link(url: str, chat_id: int, user_id: int) -> str:
    u = (url or '').strip()
    base = f"{chat_id}:{user_id}:{u}".encode('utf-8', errors='ignore')
    key = hashlib.sha1(base).hexdigest()[:10]
    # Store in unified session manager (fixed TTL).
    SESSION_MANAGER.create(
        '115copy',
        token=key,
        chat_id=int(chat_id or 0),
        user_id=int(user_id or 0),
        message_id=0,
        data={'url': u},
        ttl_sec=15 * 60,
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
    rows.append([{'text': '🔗 复制链接', 'callback_data': f"{COPY_CB_PREFIX}{key}"}])
    return {'inline_keyboard': rows}


def _human_bytes(n: int) -> str:
    """Human-readable bytes (base 1024)."""
    try:
        n = int(n)
    except (ValueError, TypeError) as e:
        biz.detail("字节数转换失败（已忽略）", input=n, reason=type(e).__name__)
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

    def _clean_line(s: str) -> str:
        return re.sub(r"\s+", " ", str(s or "")).strip()

    u = (url or '').strip()
    low = u.lower()

    kind = 'LINK'
    key_short = '—'
    size_bytes: Optional[int] = None
    url_hint = ''

    if low.startswith('magnet:') or bool(_MAGNET_BTIH_RE.search(u)):
        kind = 'MAGNET'
        btih = _extract_magnet_btih(u)
        key_short = _short_hash(btih, head=8, tail=6) if btih else '—'
    elif low.startswith('ed2k://'):
        kind = 'ED2K'
        _can, key = _canonical_ed2k(u)
        hh = ''
        ss = ''
        if key and key.startswith('ed2k:'):
            parts = key.split(':')
            if len(parts) >= 3:
                hh = parts[1]
                ss = parts[2]
        if hh:
            key_short = _short_hash(hh, head=8, tail=6)
        if ss:
            try:
                size_bytes = int(ss)
            except (ValueError, TypeError) as e:
                biz.detail(
                    "ℹ️ ED2K 文件大小解析失败：无法将大小字符串转换为字节数。"
                    "可能原因：ED2K 链接格式异常或大小字段缺失。"
                    "影响：该文件将不显示大小信息，不影响其他功能",
                    size_str=ss,
                    reason=type(e).__name__,
                )
                size_bytes = None
    elif low.startswith(('http://', 'https://', 'ftp://')):
        kind = 'URL'
        try:
            p = urlparse(u)
            host = p.netloc
            path = p.path or '/'
            url_hint = f"{host}{path}"
            if len(url_hint) > 80:
                url_hint = url_hint[:78] + '…'
        except ValueError as e:
            biz.detail(
                "ℹ️ URL 解析失败：无法从 URL 中提取主机名和路径。"
                "可能原因：URL 格式不符合标准或包含特殊字符。"
                "影响：将显示完整 URL，不影响功能",
                url=u[:50],
                reason=type(e).__name__,
            )
            url_hint = ''

    src = _source_label_simple(chat_id, user_id)
    tline = _clean_line(title) or _clean_line(title_or_guess) or '（未命名）'

    # Safety: prevent very long dn/title from breaking Telegram message limit
    MAX_TITLE_CHARS = 180
    if len(tline) > MAX_TITLE_CHARS:
        tline = tline[: MAX_TITLE_CHARS - 1] + '…'

    lines: List[str] = []
    if top1:
        lines.append(_clean_line(top1))
    if top2:
        lines.append(_clean_line(top2))

    lines.append(f"🎬 标题：{tline}")
    lines.append(f"🧩 类型：{kind}")

    if kind in ('MAGNET', 'ED2K'):
        lines.append(f"🔑 校验：{key_short}")

    if kind == 'ED2K' and size_bytes is not None:
        hb = _human_bytes(size_bytes)
        if hb:
            lines.append(f"📦 大小：{hb}（{size_bytes}）")
        else:
            lines.append(f"📦 大小：{size_bytes}")

    if kind == 'URL' and url_hint:
        lines.append(f"🌐 URL：{url_hint}")

    lines.append(f"👤 来源：{src}")
    lines.append(f"🧹 去重：{dedup_text}")
    return "\n".join([x for x in lines if x]).strip()


# Legacy names re-exported by cloud115_flow
_COPY_CB_PREFIX = COPY_CB_PREFIX
_COPY_MAP = COPY_MAP
