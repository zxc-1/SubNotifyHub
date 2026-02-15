from __future__ import annotations

from typing import Any, Dict, List

from tg_bot.callbacks.prefixes import CBPrefix

# NOTE: callback prefix must match tg_bot.common.pick_ui.CB_PREFIX
CB_PREFIX = CBPrefix.PICK


def _build_pick_keyboard(token: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """v1.7.19 pick keyboard (no explicit cancel button)."""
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
                "callback_data": f"{CB_PREFIX}{token}:{idx}",
            }
        )

    rows = []
    for i in range(0, len(btns), 2):
        rows.append(btns[i : i + 2])
    return {"inline_keyboard": rows}
