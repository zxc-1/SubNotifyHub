from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.test_app_dispatch_message_live_helpers_pr106 import _load_dispatch_message_with_fake_helper_modules

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


def test_dispatch_message_pending_rule_input_uses_direct_hotlist_ui_pages_submodule(monkeypatch) -> None:
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    seen: list[str] = []
    sent: list[tuple[int, str]] = []
    sys_modules = __import__("sys").modules

    message_module._get_pending_rule_input = lambda **_kwargs: {
        "owner_chat_id": 0,
        "list_key": "hk",
        "list_url": "https://example.com/list",
        "chat_type": "private",
        "message_id": 88,
        "panel_token": "panel-1",
        "field": "kw_white",
    }
    message_module._delete_pending_rule_input = lambda **_kwargs: 1

    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_rules_module = ModuleType("douban_hotlist.rules")
    douban_rules_module.normalize_keywords = lambda text: [text]
    douban_rules_module.read_auto_rules = lambda filters: {}
    douban_store_module = ModuleType("douban_hotlist.store")
    douban_store_module.get_subscription = lambda **kwargs: {}
    douban_store_module.patch_subscription_filters = lambda **kwargs: None
    douban_utils_module = ModuleType("douban_hotlist.utils")
    douban_utils_module.canonical_list_url = lambda list_key: f"https://example.com/{list_key}"

    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    stale_hotlist_ui = ModuleType("tg_bot.features.hotlist.ui")

    def _stale_owner_chat_id(_chat_id: int) -> int:
        raise AssertionError("不应命中 stale hotlist.ui._owner_chat_id")

    async def _stale_render_rules_panel_in_message(**_kwargs) -> None:
        raise AssertionError("不应命中 stale hotlist.ui._render_rules_panel_in_message")

    stale_hotlist_ui._owner_chat_id = _stale_owner_chat_id
    stale_hotlist_ui._render_rules_panel_in_message = _stale_render_rules_panel_in_message

    live_hotlist_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")

    def _live_owner_chat_id(chat_id: int) -> int:
        seen.append(f"owner:{chat_id}")
        return chat_id + 1000

    async def _live_render_rules_panel_in_message(**kwargs) -> None:
        seen.append(f"render:{kwargs['list_key']}:{kwargs['message_id']}")

    live_hotlist_ui_pages._owner_chat_id = _live_owner_chat_id
    live_hotlist_ui_pages._render_rules_panel_in_message = _live_render_rules_panel_in_message

    hotlist_pkg.ui = stale_hotlist_ui
    hotlist_pkg.ui_pages = live_hotlist_ui_pages

    for name, module in {
        "douban_hotlist": douban_pkg,
        "douban_hotlist.rules": douban_rules_module,
        "douban_hotlist.store": douban_store_module,
        "douban_hotlist.utils": douban_utils_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.ui": stale_hotlist_ui,
        "tg_bot.features.hotlist.ui_pages": live_hotlist_ui_pages,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    message_module.tg_send_message = _fake_send_message

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="取消",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert seen == ["owner:10", "render:hk:88"]
    assert sent == [(10, "已取消输入")]


def test_dispatch_message_source_does_not_keep_hotlist_ui_facade_import_for_pending_rule_input() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.features.hotlist.ui import _owner_chat_id, _render_rules_panel_in_message" not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source


def test_dispatch_message_pending_rule_cancel_keeps_success_even_if_panel_refresh_fails(monkeypatch) -> None:
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    sent: list[tuple[int, str]] = []
    sys_modules = __import__("sys").modules

    message_module._get_pending_rule_input = lambda **_kwargs: {
        "owner_chat_id": 0,
        "list_key": "hk",
        "list_url": "https://example.com/list",
        "chat_type": "private",
        "message_id": 88,
        "panel_token": "panel-1",
        "field": "kw_white",
    }

    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_rules_module = ModuleType("douban_hotlist.rules")
    douban_rules_module.normalize_keywords = lambda text: [text]
    douban_rules_module.read_auto_rules = lambda filters: {}
    douban_store_module = ModuleType("douban_hotlist.store")
    douban_store_module.get_subscription = lambda **kwargs: {}
    douban_store_module.patch_subscription_filters = lambda **kwargs: None
    douban_utils_module = ModuleType("douban_hotlist.utils")
    douban_utils_module.canonical_list_url = lambda list_key: f"https://example.com/{list_key}"

    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_ui_pages_module = ModuleType("tg_bot.features.hotlist.ui_pages")
    hotlist_ui_pages_module._owner_chat_id = lambda chat_id: chat_id

    async def _boom_render_rules_panel_in_message(**_kwargs) -> None:
        raise RuntimeError("render failed")

    hotlist_ui_pages_module._render_rules_panel_in_message = _boom_render_rules_panel_in_message

    for name, module in {
        "douban_hotlist": douban_pkg,
        "douban_hotlist.rules": douban_rules_module,
        "douban_hotlist.store": douban_store_module,
        "douban_hotlist.utils": douban_utils_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.ui_pages": hotlist_ui_pages_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    message_module.tg_send_message = _fake_send_message

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="取消",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert sent == [(10, "已取消输入")]


def test_dispatch_message_pending_rule_update_keeps_success_even_if_panel_refresh_fails(monkeypatch) -> None:
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []
    sys_modules = __import__("sys").modules
    message_module._delete_pending_rule_input = lambda **_kwargs: 1

    message_module._get_pending_rule_input = lambda **_kwargs: {
        "owner_chat_id": 0,
        "list_key": "hk",
        "list_url": "https://example.com/list",
        "chat_type": "private",
        "message_id": 88,
        "panel_token": "panel-1",
        "field": "kw_white",
    }

    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_rules_module = ModuleType("douban_hotlist.rules")
    douban_rules_module.normalize_keywords = lambda text: [text]
    douban_rules_module.read_auto_rules = lambda filters: {}
    douban_store_module = ModuleType("douban_hotlist.store")
    douban_store_module.get_subscription = lambda **kwargs: {"filters": {"auto_rules": {}}}
    douban_store_module.patch_subscription_filters = lambda **kwargs: patched.append(kwargs)
    douban_utils_module = ModuleType("douban_hotlist.utils")
    douban_utils_module.canonical_list_url = lambda list_key: f"https://example.com/{list_key}"

    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_ui_pages_module = ModuleType("tg_bot.features.hotlist.ui_pages")
    hotlist_ui_pages_module._owner_chat_id = lambda chat_id: chat_id

    async def _boom_render_rules_panel_in_message(**_kwargs) -> None:
        raise RuntimeError("render failed")

    hotlist_ui_pages_module._render_rules_panel_in_message = _boom_render_rules_panel_in_message

    for name, module in {
        "douban_hotlist": douban_pkg,
        "douban_hotlist.rules": douban_rules_module,
        "douban_hotlist.store": douban_store_module,
        "douban_hotlist.utils": douban_utils_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.ui_pages": hotlist_ui_pages_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    message_module.tg_send_message = _fake_send_message

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="drama",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert patched == [{"chat_id": 10, "list_key": "hk", "patch": {"auto_rules": {"kw_white": ["drama"]}}}]
    assert sent == [(10, "✅ 已更新规则")]
