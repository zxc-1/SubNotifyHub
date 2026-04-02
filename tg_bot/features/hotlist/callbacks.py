"""Douban hotlist feature: callback processors."""

from __future__ import annotations

from importlib import import_module


def _ui_router_flow_module():
    return import_module("tg_bot.features.hotlist.ui_router_flow")


async def handle_hotlist_callback(cb) -> None:
    return await _ui_router_flow_module().handle_hotlist_callback(cb)


__all__ = ["handle_hotlist_callback"]
