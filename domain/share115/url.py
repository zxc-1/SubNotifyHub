"""115 share URL helpers (pure).

No settings access, no network I/O.

Callers may pass a default host ...
"""

from __future__ import annotations

import html
import re
from typing import Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

__all__ = [
    "parse_share_url",
    "normalize_share_host",
    "default_share_host",
    "pick_share_host_from_url",
    "build_share_url",
]


def _host_is_allowed_115(host: str) -> bool:
    """Return True when host is exactly a known 115 share host or its subdomain."""
    h = str(host or "").strip().lower()
    if not h:
        return False
    for dom in ("115.com", "115cdn.com", "anxia.com"):
        if h == dom or h.endswith("." + dom):
            return True
    return False


_SHARE_CODE_RE = re.compile(r"/s/([0-9a-zA-Z]+)", re.I)
_TRAILING_BRACKETED_NOTE_RE = re.compile(r"\s+\[[^\[\]]*\]\s*$")


def _normalize_raw_share_url(url: str) -> str:
    raw = (url or "").strip()
    try:
        raw = html.unescape(raw)
    except (ValueError, TypeError):
        pass
    raw = _TRAILING_BRACKETED_NOTE_RE.sub("", raw).strip()
    try:
        raw = raw.rstrip("\"'<>[](){}.,;:!?，。！？、”’：；").strip()
    except (IndexError, TypeError):
        pass
    if raw.lower().startswith("//"):
        return "https:" + raw
    if re.match(r"(?i)^(?:[a-z0-9-]+\.)*(?:115\.com|115cdn\.com|anxia\.com)/", raw.lower()):
        return "https://" + raw
    return raw


def _has_invalid_url_brackets(raw: str) -> bool:
    return "[" in raw and not bool(re.match(r"^[a-z][a-z0-9+.-]*://\[[0-9a-fA-F:]+\]", raw, re.I))


def _is_allowed_share_url(raw: str, parsed) -> bool:
    try:
        host = str(parsed.netloc or "").strip().lower()
        if host:
            return _host_is_allowed_115(host)
        low = raw.lower()
        return bool(low.startswith("/s/") or re.match(r"(?i)^(?:https?://|//)?(?:[a-z0-9-]+\.)*(?:115\.com|115cdn\.com|anxia\.com)/", low))
    except (AttributeError, TypeError, ValueError):
        return False


def _extract_share_code(path: str) -> Optional[str]:
    try:
        path = unquote(path or "")
    except (ValueError, TypeError):
        path = path or ""
    match = _SHARE_CODE_RE.search(path)
    if not match:
        return None
    try:
        return str(match.group(1) or "").strip().lower() or None
    except (IndexError, AttributeError, TypeError):
        return match.group(1)


def _receive_from_qs(raw_qs: str) -> Optional[str]:
    qs0 = parse_qs(raw_qs or "")
    qs = {str(k or "").lower(): (v or []) for k, v in (qs0 or {}).items()}
    for key in ("password", "receive_code", "pwd", "code"):
        if key in qs and qs.get(key):
            return str((qs.get(key) or [""])[0] or "").strip()
    return None


def _receive_from_fragment(fragment: str) -> Optional[str]:
    frag = (fragment or "").strip()
    if not frag:
        return None
    if "=" in frag or "&" in frag:
        return _receive_from_qs(frag)
    if re.fullmatch(r"[0-9A-Za-z]{3,16}", frag):
        return frag
    return None


def parse_share_url(url: str) -> Tuple[Optional[str], Optional[str]]:
    """Parse 115 share url and return (share_code, receive_code/password)."""
    raw = _normalize_raw_share_url(url)
    if not raw or _has_invalid_url_brackets(raw):
        return None, None

    try:
        parsed = urlparse(raw)
    except (ValueError, TypeError):
        return None, None
    if not _is_allowed_share_url(raw, parsed):
        return None, None

    share_code = _extract_share_code(parsed.path or "")
    receive = _receive_from_qs(parsed.query or "") or _receive_from_fragment(parsed.fragment or "")
    return share_code, receive


def default_share_host(configured_default: str | None = None) -> str:
    v = str(configured_default or "").strip().lower()
    if v in ("115.com", "115cdn.com", "anxia.com"):
        return v
    return "115.com"


def normalize_share_host(host: str | None, *, configured_default: str | None = None) -> str:
    h = str(host or "").strip().lower()
    if not h:
        return default_share_host(configured_default)
    h = re.sub(r"^https?://", "", h)
    h = h.split("/", 1)[0]
    h = h.split(":", 1)[0]
    h = h.strip(".")

    for dom in ("115cdn.com", "115.com", "anxia.com"):
        if h == dom or h.endswith("." + dom):
            return dom
    return default_share_host(configured_default)


def pick_share_host_from_url(url: str, *, configured_default: str | None = None) -> str:
    raw = str(url or "").strip()
    if not raw:
        return default_share_host(configured_default)
    try:
        raw = html.unescape(raw)
    except (ValueError, TypeError):
        pass
    raw = _TRAILING_BRACKETED_NOTE_RE.sub("", raw).strip()
    low0 = raw.lower()
    if low0.startswith("//"):
        raw2 = "https:" + raw
    elif re.match(r"(?i)^(?:[a-z0-9-]+\.)*(?:115\.com|115cdn\.com|anxia\.com)/", low0):
        raw2 = "https://" + raw
    else:
        raw2 = raw
    # Python 3.12+ urlparse 会对方括号进行 IPv6 校验
    if "[" in raw2:
        ipv6_pattern = re.match(r"^[a-z][a-z0-9+.-]*://\[[0-9a-fA-F:]+\]", raw2, re.I)
        if not ipv6_pattern:
            return default_share_host(configured_default)
    try:
        u = urlparse(raw2)
        return normalize_share_host(u.hostname or "", configured_default=configured_default)
    except (ValueError, TypeError, AttributeError):
        return default_share_host(configured_default)


def build_share_url(
    share_code: str,
    receive_code: str | None = None,
    base_host: str | None = None,
    *,
    configured_default: str | None = None,
) -> str:
    sc = str(share_code or "").strip()
    if not sc:
        return ""

    host = normalize_share_host(base_host, configured_default=configured_default) if base_host else default_share_host(configured_default)
    pwd = str(receive_code or "").strip() or None
    if pwd:
        return f"https://{host}/s/{sc}?password={pwd}"
    return f"https://{host}/s/{sc}"
