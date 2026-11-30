from __future__ import annotations

import asyncio
from pathlib import Path

import douban_hotlist.rules as rules_module
import douban_hotlist.store as store_module
import douban_hotlist.utils as utils_module
import tg_bot.app.dispatch_message as message_module
import tg_bot.features.hotlist.ui as hotlist_ui
import tg_bot.features.hotlist.ui_pages as hotlist_ui_pages

MODULE_PATH = Path(message_module.__file__)


def test_dispatch_message_pending_rule_input_uses_direct_hotlist_ui_pages_submodule(monkeypatch) -> None:
    seen: list[str] = []
    sent: list[tuple[int, str]] = []

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    async def _live_render_rules_panel_in_message(**kwargs) -> None:
        seen.append(f"render:{kwargs['list_key']}:{kwargs['message_id']}")

    def _live_owner_chat_id(chat_id: int) -> int:
        seen.append(f"owner:{chat_id}")
        return chat_id + 1000

    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 0,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 88,
            "panel_token": "panel-1",
            "field": "kw_white",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **_kwargs: 1)
    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: {})
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: {})
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: None)
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")
    monkeypatch.setattr(hotlist_ui_pages, "owner_chat_id", _live_owner_chat_id)
    monkeypatch.setattr(hotlist_ui_pages, "render_rules_panel_in_message", _live_render_rules_panel_in_message)
    monkeypatch.setattr(
        hotlist_ui,
        "_owner_chat_id",
        lambda _chat_id: (_ for _ in ()).throw(AssertionError("不应命中 stale hotlist.ui._owner_chat_id")),
    )
    monkeypatch.setattr(
        hotlist_ui,
        "_render_rules_panel_in_message",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("不应命中 stale hotlist.ui._render_rules_panel_in_message")),
    )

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
    assert "dispatch_message_deps" not in source
    assert "from tg_bot.features.hotlist import ui_pages as hotlist_ui_pages" in source
    assert "hotlist_ui_pages._owner_chat_id" not in source
    assert "hotlist_ui_pages._render_rules_panel_in_message" not in source


def test_dispatch_message_pending_rule_cancel_keeps_success_even_if_panel_refresh_fails(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []

    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 0,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 88,
            "panel_token": "panel-1",
            "field": "kw_white",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **_kwargs: 1)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: {})
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: {})
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: None)
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")
    monkeypatch.setattr(hotlist_ui_pages, "owner_chat_id", lambda chat_id: chat_id)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    async def _boom_render_rules_panel_in_message(**_kwargs) -> None:
        raise RuntimeError("render failed")

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(hotlist_ui_pages, "render_rules_panel_in_message", _boom_render_rules_panel_in_message)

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
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []

    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 0,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 88,
            "panel_token": "panel-1",
            "field": "kw_white",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **_kwargs: 1)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: {})
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: {"filters": {"auto_rules": {}}})
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: patched.append(kwargs))
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")
    monkeypatch.setattr(hotlist_ui_pages, "owner_chat_id", lambda chat_id: chat_id)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    async def _boom_render_rules_panel_in_message(**_kwargs) -> None:
        raise RuntimeError("render failed")

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(hotlist_ui_pages, "render_rules_panel_in_message", _boom_render_rules_panel_in_message)

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="drama",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert patched == [{"chat_id": 10, "list_key": "hk", "patch": {"auto_rules": {"kw_white": ["drama"]}}, "expected_version": 0, "expected_generation": None}]
    assert sent == [(10, "✅ 已更新规则")]
