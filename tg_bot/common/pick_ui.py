from __future__ import annotations

import html as _html
from importlib import import_module
from typing import Any, Dict, List

from core.logging import get_biz_logger
from settings.urls import get_tmdb_detail_url

biz = get_biz_logger(__name__)


def _pick_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.PICK)


def __getattr__(name: str):
    if name == "CB_PREFIX":
        return _pick_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"CB_PREFIX"})


def format_candidate_line(idx: int, c: Dict[str, Any]) -> str:
    """Format a TMDB candidate line for human display.

    This line may be rendered with parse_mode=HTML (when we include a TMDB
    hyperlink), so we MUST escape dynamic text.
    """
    title_raw = str(c.get("title") or "").strip()
    year = c.get("year")
    year_s = ""
    try:
        if year not in (None, "", 0):
            year_s = f"({int(year)})"
    except Exception:
        biz.detail(
            "ℹ️ 年份格式化失败：无法将年份转换为整数。可能原因：年份值格式不正确。影响：将使用原始值显示",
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
            "ℹ️ 评分格式化失败：无法将评分转换为浮点数。可能原因：评分值格式不正确。影响：将使用原始值显示",
            exc_info=True,
        )
        rating_s = f"⭐{rating}" if rating not in (None, "", 0) else ""

    title = _html.escape(title_raw) if title_raw else ""
    parts = [f"{idx + 1}. {icon}", title or f"TMDB {int(c.get('tmdb_id') or 0)}", year_s, rating_s]

    # Add a compact clickable TMDB link.
    try:
        tid = int(c.get("tmdb_id") or c.get("id") or 0)
    except Exception:
        biz.detail(
            "ℹ️ [TMDB ID解析]失败：无法从候选项数据中提取有效的 TMDB ID。"
            "可能原因：字段缺失、类型不匹配或数据结构异常。"
            "影响：该候选项将不显示 TMDB 链接，用户无法直接跳转查看详情",
            exc_info=True,
        )
        tid = 0
    if tid > 0:
        url = get_tmdb_detail_url(mt, tid)
        parts.append(f'<a href="{_html.escape(url)}">TMDB</a>')

    return " ".join([p for p in parts if p]).strip()


def build_pick_keyboard(token: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build an inline keyboard for picking candidates.

    callback_data format: tgp:<token>:<idx|x>
    """
    prefix = _pick_cb_prefix()

    def _short(s: str, n: int) -> str:
        s2 = " ".join(str(s or "").split()).strip()
        return s2 if len(s2) <= n else (s2[: n - 1] + "…")

    rows: List[List[Dict[str, Any]]] = []
    for i, c in enumerate((candidates or [])[:8]):
        tid = c.get("tmdb_id")
        if tid in (None, "", 0):
            continue
        mt = str(c.get("media_type") or "movie").strip().lower()
        badge = "📺" if mt == "tv" else "🎬"
        title = _short(str(c.get("title") or ""), 20)
        year = str(c.get("year") or "").strip()
        y = f"({year})" if year else ""
        if not title:
            title = f"TMDB {int(tid)}"
        label = f"{i + 1}{badge} {title}{y}".strip()
        rows.append(
            [
                {
                    # Telegram button text limit is 64 chars; keep conservative.
                    "text": label[:40],
                    "callback_data": f"{prefix}{token}:{i}",
                }
            ]
        )
    rows.append([{"text": "取消", "callback_data": f"{prefix}{token}:x"}])
    return {"inline_keyboard": rows}
