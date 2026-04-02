"""Common URL pattern helpers.

Keep cross-feature URL match rules centralized here to avoid drift.

Current scope:
- HDHive URLs (used by parser / telegra resolver / feature handler)
"""

from __future__ import annotations

import re

# NOTE: keep it intentionally strict to avoid false positives.
_HDHIVE_RE = re.compile(r"https?://hdhive\.com/(tv|movie)/[\w-]+", re.IGNORECASE)


def extract_hdhive_url(text: str) -> str | None:
    """Extract canonical HDHive URL from a text fragment.

    Some upstream sources (HTML attributes / markdown) may include trailing
    characters after URL (e.g. quotes, tags). This function returns the matched
    URL substring.
    """
    s = str(text or "").strip()
    if not s:
        return None
    m = _HDHIVE_RE.search(s)
    if not m:
        return None
    return str(m.group(0) or "").strip() or None


def is_hdhive_url(url: str) -> bool:
    """Return True if the given URL looks like a HDHive detail page."""
    u = str(url or "").strip()
    if not u:
        return False
    ex = extract_hdhive_url(u)
    return bool(ex) and ex == u
