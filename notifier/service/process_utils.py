from __future__ import annotations

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


import re
from typing import Optional

from core.metrics import metrics

def _guess_resolution_from_item_raw(item_raw):
    """Try to guess resolution (height) from Emby webhook raw JSON as a fallback."""
    try:
        # Some payloads include MediaStreams at root
        streams = item_raw.get("MediaStreams")
        if isinstance(streams, list):
            for s in streams:
                if isinstance(s, dict) and str(s.get("Type") or "").lower() == "video":
                    h = s.get("Height") or s.get("height")
                    if isinstance(h, int) and h > 0:
                        return h
        # Common: MediaSources[0].MediaStreams
        sources = item_raw.get("MediaSources") or []
        if isinstance(sources, list) and sources:
            first = sources[0]
            if isinstance(first, dict):
                streams = first.get("MediaStreams") or first.get("mediaStreams")
                if isinstance(streams, list):
                    for s in streams:
                        if isinstance(s, dict) and str(s.get("Type") or "").lower() == "video":
                            h = s.get("Height") or s.get("height")
                            if isinstance(h, int) and h > 0:
                                return h
        # Rare: direct Height field
        h = item_raw.get("Height") or item_raw.get("height")
        if isinstance(h, int) and h > 0:
            return h
    except Exception:
        biz.detail("⚠️ 解析 item_raw 分辨率失败", exc_info=True)
        return None
    return None

def _guess_resolution_from_path(path: str):
    """Guess resolution height from filename/path tags.

    Examples: 2160p / 4k, 1080p, 720p, 576p, 480p.
    Returns an int height (e.g. 1080) or None.
    """
    try:
        if not path:
            return None
        s = str(path).lower()
        # Common tags
        if '2160p' in s or '4k' in s:
            return 2160
        if '1080p' in s:
            return 1080
        if '720p' in s:
            return 720
        if '576p' in s:
            return 576
        if '480p' in s:
            return 480
        # Also match patterns like 1920x1080
        mm = re.search(r"(\d{3,4})x(\d{3,4})", s)
        if mm:
            h = int(mm.group(2))
            if h > 0:
                return h
    except Exception:
        biz.detail("⚠️ 从路径猜测分辨率失败", exc_info=True)
        return None
    return None



# ------------- metrics helpers -------------

_LIB_METRICS_MAX = 50
_known_library_metric_keys: set[str] = set()


def _sanitize_metric_fragment(v: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in v)


def _inc_library_metric(library_name: Optional[str]) -> None:
    """Avoid unbounded counter key growth by limiting distinct library metrics."""
    if not library_name:
        return
    key = _sanitize_metric_fragment(str(library_name))
    metric_name = f"library_{key}"
    if metric_name in _known_library_metric_keys:
        metrics.inc(metric_name)
        return
    if len(_known_library_metric_keys) < _LIB_METRICS_MAX:
        _known_library_metric_keys.add(metric_name)
        metrics.inc(metric_name)
    else:
        metrics.inc("library_other")


