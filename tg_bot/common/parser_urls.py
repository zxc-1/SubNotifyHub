from __future__ import annotations

"""URL extraction / normalization helpers.

Pure functions used by ``tg_bot.common.parser``.
"""
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


import re

def _normalize_for_extract(s: str) -> str:
    """Normalize inbound text to make URL / pattern extraction stable.

    - Strip common zero-width chars injected by clients
    - Collapse newlines/tabs into spaces
    """
    if not s:
        return ""
    # zero width space/joiner/non-joiner/BOM
    for ch in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        s = s.replace(ch, "")
    s = s.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return s




# Trailing punctuation frequently glued to URLs in chat text
_URL_TRAIL_CHARS = "\"'<>[](){}.,;:!?\n\r\t ，。！？、】【】）》…、”’：；"
_TELEGRA_RE = re.compile(r"(?i)\b(?:https?://)?(?:www\.)?telegra\.ph/[^\s]+")
_HTTP_RE = re.compile(r"(?i)\bhttps?://[^\s]+")


def _clean_http_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    try:
        while u and u[-1] in _URL_TRAIL_CHARS:
            u = u[:-1]
    except Exception:
        biz.detail(
            "ℹ️ URL 尾部清理失败：无法移除 URL 末尾的标点符号。"
            "可能原因：字符串操作异常。"
            "影响：URL 可能包含多余的标点",
            exc_info=True,
        )
        pass
    return u.strip()


def _extract_telegra_urls(t: str) -> list[str]:
    if not t:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for m in _TELEGRA_RE.finditer(t):
        u = _clean_http_url(m.group(0))
        if not u:
            continue
        low = u.lower()
        if low.startswith(("telegra.ph/", "www.telegra.ph/")):
            u = "https://" + u
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _extract_http_urls_with_context(raw: str) -> list[tuple[str, str]]:
    """Extract http(s) urls and a small context window from the original raw text."""
    if not raw:
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for m in _HTTP_RE.finditer(raw):
        u = _clean_http_url(m.group(0))
        if not u:
            continue
        if u in seen:
            continue
        seen.add(u)
        s0, e0 = m.start(), m.end()
        ctx = raw[max(0, s0 - 24) : min(len(raw), e0 + 24)]
        ctx = _normalize_for_extract(ctx)
        out.append((u, ctx.strip()))
    return out


