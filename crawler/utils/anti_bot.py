from __future__ import annotations

import html as _html
import re

_DEFAULT_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
_CHALLENGE_MARKERS = (
    "just a moment",
    "/cdn-cgi/challenge-platform/",
    "__cf$cv$params",
)
_CAPTCHA_MARKERS = ("g-recaptcha", "hcaptcha", "recaptcha")
_DENY_MARKERS = ("access denied", "permission denied", "request blocked", "blocked due to")
_SEHUATANG_SAFEID_RE = re.compile(r"""var\s+safeid\s*=\s*['"]([^'"]+)['"]""", re.IGNORECASE)


def build_browser_headers(*, user_agent: str, referer: str | None = None) -> dict[str, str]:
    h = {
        "User-Agent": user_agent,
        "Accept": _DEFAULT_ACCEPT,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        h["Referer"] = referer
    return h


def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
    return any(marker in text for marker in markers)


def looks_like_challenge(html: str) -> bool:
    if not html:
        return True
    s = html[:30000].lower()
    return any(
        (
            _contains_any(s, _CHALLENGE_MARKERS),
            "attention required" in s and "cloudflare" in s,
            "cf-chl" in s or ("challenge" in s and "cloudflare" in s),
            "verify you are human" in s or "human verification" in s,
            "static/safe/js/" in s and "safeid=" in s and "cdn-cgi/challenge-platform/scripts/jsd/main.js" in s,
            _contains_any(s, _CAPTCHA_MARKERS),
            _contains_any(s, _DENY_MARKERS),
            len(s) < 200 and ("<html" in s or "<!doctype" in s),
        )
    )


def looks_like_sehuatang_safe_gate(html: str) -> bool:
    if not html:
        return False
    s = html[:30000].lower()
    has_safe_assets = "static/safe/js/" in s
    has_gate_copy = "满18岁，请点此进入" in html or "if you are over 18" in s
    has_challenge_script = "cdn-cgi/challenge-platform" in s
    has_safeid = "var safeid=" in s
    return bool(has_safe_assets and (has_safeid or has_gate_copy or has_challenge_script))


def extract_sehuatang_safeid(html: str) -> str | None:
    if not html:
        return None
    match = _SEHUATANG_SAFEID_RE.search(html[:50000])
    if not match:
        return None
    value = str(match.group(1) or "").strip()
    return value or None


_MAGNET_RE = re.compile(
    r"magnet:\?xt=urn:btih:([A-Za-z0-9]{32,40})(?:[^\s'\"<>]*)",
    re.IGNORECASE,
)
_CLOSING_BBCODE_TAIL_RE = re.compile(r"(?:\[/[A-Za-z][A-Za-z0-9]*\])+$")


def _strip_unmatched_wrapping_delimiters(uri: str) -> str:
    cleaned = uri.rstrip(">,.。；;\n\r\t ")
    while cleaned.endswith("}") and cleaned.count("}") > cleaned.count("{"):
        cleaned = cleaned[:-1].rstrip()
    while cleaned.endswith(")") and cleaned.count(")") > cleaned.count("("):
        cleaned = cleaned[:-1].rstrip()
    while cleaned.endswith("]") and cleaned.count("]") > cleaned.count("["):
        cleaned = cleaned[:-1].rstrip()
    return cleaned


def extract_magnets(text: str) -> list[str]:
    """Extract magnet links in a more robust way than a single regex pass.

    - Unescapes HTML entities
    - Accepts 32 (base32) or 40 (hex) infohash
    """
    if not text:
        return []
    t = _html.unescape(text)
    out: list[str] = []
    for m in _MAGNET_RE.finditer(t):
        # keep full matched magnet URI, then strip forum markup that may be
        # glued to the URI without treating legal []/() in dn= as delimiters.
        full = m.group(0)
        while True:
            prev = full
            full = _CLOSING_BBCODE_TAIL_RE.sub("", full).rstrip(">,.。；;\n\r\t ")
            full = _strip_unmatched_wrapping_delimiters(full)
            if full == prev:
                break
        if full and full not in out:
            out.append(full)
    return out
