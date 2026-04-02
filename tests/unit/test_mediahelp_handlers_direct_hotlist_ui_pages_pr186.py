from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.test_mediahelp_handlers_live_helpers_pr95 import (
    _load_mediahelp_handlers_with_fake_live_helper_modules,
)

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/mediahelp/handlers.py"


def test_mediahelp_handlers_process_menu_callback_uses_direct_hotlist_ui_pages_submodule(monkeypatch) -> None:
    handlers, menu_module, _ui_module, _subscriptions_module = _load_mediahelp_handlers_with_fake_live_helper_modules(monkeypatch)
    seen: list[tuple[str, int, int, str, int | None]] = []
    sys_modules = __import__("sys").modules

    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    stale_hotlist_ui = ModuleType("tg_bot.features.hotlist.ui")

    async def _stale_show_hotlist_root(**_kwargs) -> None:
        raise AssertionError("不应命中 stale hotlist.ui.show_hotlist_root")

    stale_hotlist_ui.show_hotlist_root = _stale_show_hotlist_root

    live_hotlist_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")

    async def _live_show_hotlist_root(*, chat_id: int, user_id: int, chat_type: str, message_id: int | None = None) -> None:
        seen.append(("live", chat_id, user_id, chat_type, message_id))

    live_hotlist_ui_pages.show_hotlist_root = _live_show_hotlist_root

    hotlist_pkg.ui = stale_hotlist_ui
    hotlist_pkg.ui_pages = live_hotlist_ui_pages

    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist", hotlist_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui", stale_hotlist_ui)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_pages", live_hotlist_ui_pages)

    menu_module._MENU_CB_PREFIX = "menu_new:"

    asyncio.run(
        handlers.process_menu_callback(
            {
                "id": "cb-hotlist",
                "data": "menu_new:go:hotlist",
                "message": {"message_id": 21, "chat": {"id": 42, "type": "private"}},
                "from": {"id": 7},
            }
        )
    )

    assert seen == [("live", 42, 7, "private", 21)]


def test_mediahelp_handlers_source_does_not_keep_hotlist_ui_facade_import() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.features.hotlist.ui import show_hotlist_root" not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source
