"""UI helpers (inline keyboards) for http_other."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from .http_other_const import HTTP_OTHER_CB_PREFIX
from .http_other_parse import build_plan_text as _build_plan_text


def _build_summary_keyboard(token: str, *, share_n: int, h_n: int) -> Dict[str, Any]:
    """Summary card: share part is auto-handled, H needs confirmation."""
    rows: List[List[Dict[str, str]]] = []

    # NOTE: Telegram does not support disabled buttons; we noop when count=0.
    rows.append(
        [
            {
                "text": f"✅ 分享({share_n})",
                "callback_data": f"{HTTP_OTHER_CB_PREFIX}share:{token}",
            },
            {
                "text": f"⬇️ 预览离线({h_n})",
                "callback_data": f"{HTTP_OTHER_CB_PREFIX}offline:{token}",
            },
        ]
    )

    rows.append(
        [
            {"text": "❌ 关闭", "callback_data": f"{HTTP_OTHER_CB_PREFIX}close:{token}"},
        ]
    )

    return {"inline_keyboard": rows}


def _build_preview_keyboard(token: str, *, page: int, total_pages: int, items: List[int], sel: Set[int]) -> Dict[str, Any]:
    rows: List[List[Dict[str, str]]] = []

    # Toggle buttons (2 per row)
    buf: List[Dict[str, str]] = []
    for idx in items:
        checked = idx in sel
        buf.append(
            {
                "text": f"{idx + 1}{'✅' if checked else '⬜️'}",
                "callback_data": f"{HTTP_OTHER_CB_PREFIX}toggle:{token}:{idx}",
            }
        )
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)

    nav: List[Dict[str, str]] = []
    if total_pages > 1:
        if page > 0:
            nav.append({"text": "⬅️ 上一页", "callback_data": f"{HTTP_OTHER_CB_PREFIX}page:{token}:{page - 1}"})
        nav.append({"text": f"第 {page + 1}/{total_pages} 页", "callback_data": f"{HTTP_OTHER_CB_PREFIX}noop:{token}"})
        if page < (total_pages - 1):
            nav.append({"text": "➡️ 下一页", "callback_data": f"{HTTP_OTHER_CB_PREFIX}page:{token}:{page + 1}"})
    if nav:
        rows.append(nav)

    rows.append(
        [
            {"text": "✅ 推荐全选", "callback_data": f"{HTTP_OTHER_CB_PREFIX}selrec:{token}"},
            {"text": "🚫 全不选", "callback_data": f"{HTTP_OTHER_CB_PREFIX}selnone:{token}"},
        ]
    )

    rows.append(
        [
            {"text": "📋 计划", "callback_data": f"{HTTP_OTHER_CB_PREFIX}plan:{token}"},
            {"text": f"📥 提交({len(sel)})", "callback_data": f"{HTTP_OTHER_CB_PREFIX}commit:{token}"},
        ]
    )

    rows.append(
        [
            {"text": "⬅️ 返回汇总", "callback_data": f"{HTTP_OTHER_CB_PREFIX}back:{token}"},
            {"text": "取消", "callback_data": f"{HTTP_OTHER_CB_PREFIX}close:{token}"},
        ]
    )

    return {"inline_keyboard": rows}


def _build_plan_keyboard(token: str) -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "📥 确认提交", "callback_data": f"{HTTP_OTHER_CB_PREFIX}commit:{token}"},
                {"text": "⬅️ 返回修改", "callback_data": f"{HTTP_OTHER_CB_PREFIX}offline:{token}"},
            ],
            [
                {"text": "取消", "callback_data": f"{HTTP_OTHER_CB_PREFIX}close:{token}"},
            ],
        ]
    }


# ---- Public wrapper names expected by orchestrator code ----


def build_summary_keyboard(token: str, *, share_n: int, h_n: int) -> Dict[str, Any]:
    return _build_summary_keyboard(token, share_n=share_n, h_n=h_n)


def build_preview_keyboard(token: str, *, page: int, total_pages: int, items: List[int], sel: Set[int]) -> Dict[str, Any]:
    return _build_preview_keyboard(token, page=page, total_pages=total_pages, items=items, sel=sel)


def build_plan_text(urls: List[str], selected: Set[int]) -> str:
    return _build_plan_text(urls, selected)


def build_plan_keyboard(token: str) -> Dict[str, Any]:
    return _build_plan_keyboard(token)
