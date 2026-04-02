"""Share parsing helpers (pure functions).

This module centralizes share URL normalization and lightweight extraction.
"""

from __future__ import annotations

from typing import Optional, Tuple

from core.logging import get_biz_logger
from integrations.share115 import build_share_url, parse_share_url, pick_share_host_from_url

biz = get_biz_logger(__name__)


def parse_share_link(share_url: str) -> Tuple[str, str]:
    """Parse a 115 share URL into (share_code, receive_code)."""
    share_code, receive_code = parse_share_url(str(share_url or ""))
    return str(share_code or "").strip(), str(receive_code or "").strip()


def canonicalize_share_link(share_url: str) -> str:
    """Return a canonical share URL (best-effort).

    If the input is not a normal 115 share link, returns the original string.
    """
    u = str(share_url or "").strip()
    if not u:
        return u
    share_code, receive_code = parse_share_link(u)
    if not share_code:
        return u
    try:
        host = pick_share_host_from_url(u)
    except Exception as e:
        biz.warn_once("获取分享主机失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        host = None
    try:
        canon = build_share_url(share_code, receive_code or None, host)
    except Exception as e:
        biz.warn_once("构建分享链接失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        canon = ""
    return canon or u


def with_receive_code(share_url: str, receive_code: Optional[str]) -> str:
    """Return canonical URL with the given receive_code (best-effort)."""
    u = str(share_url or "").strip()
    sc, _rc = parse_share_link(u)
    if not sc:
        return u
    try:
        host = pick_share_host_from_url(u)
    except Exception as e:
        biz.warn_once("获取分享主机失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        host = None
    try:
        return build_share_url(sc, str(receive_code or "").strip() or None, host) or u
    except Exception as e:
        biz.warn_once("构建分享链接失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return u
