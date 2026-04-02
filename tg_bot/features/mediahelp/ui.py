from __future__ import annotations

from importlib import import_module
from typing import Any, Dict

from forward_bridge.seasons import parse_selected_seasons


def _menu_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.MENU)


def kb_back_to_link() -> Dict[str, Any]:
    return {"inline_keyboard": [[{"text": "⬅️ 返回", "callback_data": f"{_menu_cb_prefix()}go:link"}]]}


def _fmt_season_brief(ent: Dict[str, Any]) -> str:
    """Show season filter brief if enabled."""
    if not isinstance(ent, dict):
        return ""
    mt = str(ent.get("media_type") or "").strip().lower()
    if mt != "tv":
        return ""
    raw = ent.get("raw")
    params = None
    if isinstance(raw, dict):
        params = raw.get("params")
    sel = None
    if isinstance(params, dict):
        sel = params.get("selected_seasons")
    is_all, seasons = parse_selected_seasons(sel)
    if is_all:
        return "（全季）"
    if not seasons:
        return ""
    seasons = sorted(set([int(x) for x in seasons if int(x) > 0]))
    if len(seasons) <= 5:
        return "（" + ",".join([f"S{n:02d}" for n in seasons]) + "）"
    return f"（S{seasons[0]:02d}…S{seasons[-1]:02d} 共{len(seasons)}季）"


__all__ = ["kb_back_to_link", "_fmt_season_brief"]
