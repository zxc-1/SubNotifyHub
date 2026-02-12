from __future__ import annotations

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

from typing import Any, Dict, List

from tg_bot.callbacks.prefixes import CBPrefix


CB_PREFIX = CBPrefix.PICK  # Telegram pick callback prefix


def format_candidate_line(idx: int, c: Dict[str, Any]) -> str:
    """Format a TMDB candidate line for human display."""
    title = str(c.get("title") or "").strip()
    year = c.get("year")
    year_s = ""
    try:
        if year not in (None, "", 0):
            year_s = f"({int(year)})"
    except Exception:
        biz.detail(
            "ℹ️ 年份格式化失败：无法将年份转换为整数。"
            "可能原因：年份值格式不正确。"
            "影响：将使用原始值显示",
            exc_info=True,
        )
        year_s = f"({year})" if year else ""

    mt = str(c.get("media_type") or "movie").strip().lower()
    icon = "📺" if mt == "tv" else "🎬"

    rating = c.get("rating")
    rating_s = ""
    try:
        if rating not in (None, "", 0):
            rating_s = f"⭐{float(rating):.1f}"
    except Exception:
        biz.detail(
            "ℹ️ 评分格式化失败：无法将评分转换为浮点数。"
            "可能原因：评分值格式不正确。"
            "影响：将使用原始值显示",
            exc_info=True,
        )
        rating_s = f"⭐{rating}" if rating not in (None, "", 0) else ""

    parts = [f"{icon} {idx + 1}.", title, year_s, rating_s]
    return " ".join([p for p in parts if p]).strip()


def build_pick_keyboard(token: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build an inline keyboard for picking candidates.

    callback_data format: tgp:<token>:<idx|x>
    """
    rows: List[List[Dict[str, Any]]] = []
    for i, c in enumerate((candidates or [])[:8]):
        tid = c.get("tmdb_id")
        if tid in (None, "", 0):
            continue
        mt = str(c.get("media_type") or "movie").strip().lower()
        badge = "📺" if mt == "tv" else "🎬"
        rows.append(
            [
                {
                    "text": f"{i + 1}{badge}",
                    "callback_data": f"{CB_PREFIX}{token}:{i}",
                }
            ]
        )
    rows.append([{"text": "取消", "callback_data": f"{CB_PREFIX}{token}:x"}])
    return {"inline_keyboard": rows}
