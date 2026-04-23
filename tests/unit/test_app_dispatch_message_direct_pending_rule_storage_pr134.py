from __future__ import annotations

import asyncio
from pathlib import Path

import douban_hotlist.rules as rules_module
import douban_hotlist.store as store_module
import douban_hotlist.utils as utils_module
import tg_bot.app.dispatch_message as message_module

MODULE_PATH = Path(message_module.__file__)


def test_dispatch_message_pending_rule_input_uses_direct_storage_submodule(monkeypatch) -> None:
    seen: list[str] = []
    sent: list[tuple[int, str]] = []

    def _live_get_pending_rule_input(*, chat_id: int, user_id: int):
        seen.append("live-get")
        return {
            "owner_chat_id": 99,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 0,
            "panel_token": "",
            "field": "kw_white",
        }

    def _live_delete_pending_rule_input(*, chat_id: int, user_id: int):
        seen.append("live-delete")
        return 1

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "_get_pending_rule_input", _live_get_pending_rule_input)
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", _live_delete_pending_rule_input)
    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: {})
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: {})
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: None)
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="取消",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert seen == ["live-get", "live-delete"]
    assert sent == [(10, "已取消输入")]


def test_dispatch_message_source_does_not_keep_storage_package_root_import_for_pending_rule_input() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import delete_pending_rule_input, get_pending_rule_input" not in source
    assert "from tg_bot.storage import delete_pending_rule_input" not in source
    assert "dispatch_message_deps" not in source
