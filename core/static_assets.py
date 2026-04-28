"""Static asset URL helpers for source-only serving.

Admin frontend now serves source files from ``/static`` directly.
"""

from __future__ import annotations


def static_url(rel_path: str) -> str:
    """Return the source URL for a static asset.

    Args:
        rel_path: path relative to /static, e.g. "js/common.js".

    Returns:
        URL path starting with /static/.
    """

    rp = (rel_path or "").lstrip("/").strip()
    if not rp:
        return "/static/"
    return f"/static/{rp}"
