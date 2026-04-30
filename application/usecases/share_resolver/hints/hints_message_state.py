# -*- coding: utf-8 -*-
"""Message-derived hint state helpers."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from .hints_clean_title import extract_clean_title_year_from_message
from .hints_extraction import _extract_share_fragment_hint


def extract_message_state(
    *,
    share_url: str,
    hint_text: Optional[str],
    hint_text_raw: Optional[str],
    append_valid_hint: Callable[[List[str], str], None],
    warn_adapter: Any,
) -> Dict[str, Any]:
    """Collect message hints and high-confidence clean title extraction."""
    hints_main: List[str] = []
    hints_msg: List[str] = []
    hints_extra: List[str] = []

    clean_title = ""
    clean_year: Optional[int] = None
    clean_conf = 0.0
    clean_media_hint: Optional[str] = None
    clean_source_line = ""
    clean_dropped_lines = 0

    share_url = (share_url or "").strip()
    if isinstance(hint_text, str) and hint_text.strip():
        hints_msg.append(hint_text.strip())

    clean_src = None
    if isinstance(hint_text_raw, str) and hint_text_raw.strip():
        clean_src = hint_text_raw
    elif isinstance(hint_text, str) and hint_text.strip():
        clean_src = hint_text

    if isinstance(clean_src, str) and clean_src.strip():
        try:
            ct = extract_clean_title_year_from_message(clean_src)
        except Exception as e:
            warn_adapter.warn(
                "清洗标题/年份提取异常：已降级为普通提示（不影响主流程）。",
                error_type=type(e).__name__,
                source=("hint_text_raw" if (hint_text_raw and hint_text_raw.strip()) else "hint_text"),
                sample=str(clean_src or "")[:120],
                exc_info=True,
            )
            ct = None
        if ct is not None and ct.title:
            clean_title = str(ct.title)
            clean_year = int(ct.year) if ct.year is not None else None
            clean_conf = float(ct.conf)
            clean_media_hint = ct.media_hint
            clean_source_line = str(ct.source_line or "")
            clean_dropped_lines = int(ct.dropped_lines or 0)
            yy = f" ({clean_year})" if clean_year is not None else ""
            clean_hint = f"{clean_title}{yy}".strip()
            append_valid_hint(hints_main, clean_hint)
            if hints_main:
                hints_main.insert(0, hints_main.pop())

    frag_hint = _extract_share_fragment_hint(share_url)
    if frag_hint:
        hints_msg.append(frag_hint)

    return {
        "hints_main": hints_main,
        "hints_msg": hints_msg,
        "hints_extra": hints_extra,
        "clean_title": clean_title,
        "clean_year": clean_year,
        "clean_conf": float(clean_conf),
        "clean_media_hint": clean_media_hint,
        "clean_source_line": clean_source_line,
        "clean_dropped_lines": int(clean_dropped_lines),
    }
