from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List

# NOTE: callback prefix must match tg_bot.common.pick_ui.CB_PREFIX


def _pick_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.PICK)


def __getattr__(name: str):
    if name == "CB_PREFIX":
        return _pick_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"CB_PREFIX"})


def _build_pick_keyboard(token: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pick keyboard for choosing a TMDB candidate.

    UX goal: show short, informative labels (idx + type + title + year), and
    always provide a clear "取消" button.
    """
    prefix = _pick_cb_prefix()
    # Grid layout: 2 columns, up to 8 items (4 rows).
    btns = []
    for idx, c in enumerate((candidates or [])[:8]):
        title = str(c.get("title") or "").strip()
        year = str(c.get("year") or "").strip()
        mt = str(c.get("media_type") or "movie").strip().lower()
        icon = "📺" if mt == "tv" else "🎬"
        # Short label fits better in grid.
        label = f"{idx + 1}{icon}"
        if title:
            label += f" {title}"
        if year:
            label += f"({year})"
        btns.append(
            {
                "text": label[:32],
                "callback_data": f"{prefix}{token}:{idx}",
            }
        )

    rows = []
    for i in range(0, len(btns), 2):
        rows.append(btns[i : i + 2])
    rows.append([{"text": "取消", "callback_data": f"{prefix}{token}:x"}])
    return {"inline_keyboard": rows}
