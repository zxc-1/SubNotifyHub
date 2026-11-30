from __future__ import annotations

import asyncio
import importlib
from pathlib import Path
from types import SimpleNamespace

import douban_hotlist.rules as rules_module
import douban_hotlist.store as store_module
import douban_hotlist.utils as utils_module
import tg_bot.app.dispatch_message as message_module
from ports import settings_provider

MODULE_PATH = Path(message_module.__file__)


def test_dispatch_message_pending_rule_input_delegates_to_owner_flow_module(monkeypatch) -> None:
    flow_module = importlib.import_module("tg_bot.app.message_pending_rule_flow")
    calls: list[dict] = []

    async def _fake_handle_pending_rule_input(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(flow_module, "handle_pending_rule_input", _fake_handle_pending_rule_input)

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="drama",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert len(calls) == 1
    assert calls[0]["text"] == "drama"
    assert calls[0]["chat_id"] == 10
    assert calls[0]["user_id"] == 20
    assert calls[0]["chat_type"] == "private"
    assert "deps" in calls[0]


def test_dispatch_message_source_keeps_only_pending_rule_flow_delegation() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "message_pending_rule_flow.handle_pending_rule_input" in source
    assert "patch_subscription_filters(chat_id=" not in source
    assert "re.fullmatch" not in source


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


def test_dispatch_message_pending_rule_hotlist_disabled_clears_pending_without_rule_update(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []
    deleted: list[dict] = []

    monkeypatch.setattr(settings_provider, "_PROVIDER_SINGLETON", lambda: SimpleNamespace(HOTLIST_ENABLED=False))
    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 99,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 0,
            "panel_token": "",
            "field": "kw_white",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **kwargs: deleted.append(kwargs) or 1)
    monkeypatch.setattr(
        message_module,
        "_pending_rule_modules",
        lambda: (_ for _ in ()).throw(AssertionError("rule modules should not load when hotlist is disabled")),
    )

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="drama",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert deleted == [{"chat_id": 10, "user_id": 20}]
    assert len(sent) == 1
    assert "热榜功能未启用" in sent[0][1]


def test_dispatch_message_source_does_not_keep_storage_package_root_import_for_pending_rule_input() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import delete_pending_rule_input, get_pending_rule_input" not in source
    assert "from tg_bot.storage import delete_pending_rule_input" not in source
    assert "dispatch_message_deps" not in source


def test_dispatch_message_pending_rule_invalid_year_input_keeps_existing_rules(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []

    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 99,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 0,
            "panel_token": "",
            "field": "year_range",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **_kwargs: 1)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: dict(filters.get("auto_rules") or {}))
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: {"filters": {"auto_rules": {"year_min": 2020, "year_max": 2024}}})
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: patched.append(kwargs))
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")
    monkeypatch.setattr(message_module.hotlist_ui_pages, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(message_module.hotlist_ui_pages, "_render_rules_panel_in_message", _noop_render_rules_panel)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="abc",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert patched == []
    assert sent == [(10, "⚠️ 年份格式无效：请输入 2020-2024、≥2022、≤2018、2023 或 不限")]


def test_dispatch_message_pending_rule_single_year_updates_exact_range(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []

    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 99,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 0,
            "panel_token": "",
            "field": "year_range",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **_kwargs: 1)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: dict(filters.get("auto_rules") or {}))
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: {"filters": {"auto_rules": {}}, "rules_version": 7, "generation": "generation-hk"})
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: patched.append(kwargs))
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")
    monkeypatch.setattr(message_module.hotlist_ui_pages, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(message_module.hotlist_ui_pages, "_render_rules_panel_in_message", _noop_render_rules_panel)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="2023",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert patched == [
        {
            "chat_id": 99,
            "list_key": "hk",
            "patch": {"auto_rules": {"year_min": 2023, "year_max": 2023}},
            "expected_version": 7,
            "expected_generation": "generation-hk",
        }
    ]
    assert sent == [(10, "✅ 已更新规则")]


def test_dispatch_message_pending_rule_missing_subscription_reports_not_found(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []

    monkeypatch.setattr(
        message_module,
        "_get_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 99,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 0,
            "panel_token": "",
            "field": "kw_white",
        },
    )
    monkeypatch.setattr(message_module, "_delete_pending_rule_input", lambda **_kwargs: 1)
    monkeypatch.setattr(rules_module, "normalize_keywords", lambda text: [text])
    monkeypatch.setattr(rules_module, "read_auto_rules", lambda filters: dict(filters.get("auto_rules") or {}))
    monkeypatch.setattr(store_module, "get_subscription", lambda **kwargs: None)
    monkeypatch.setattr(store_module, "patch_subscription_filters", lambda **kwargs: patched.append(kwargs))
    monkeypatch.setattr(utils_module, "canonical_list_url", lambda list_key: f"https://example.com/{list_key}")
    monkeypatch.setattr(message_module.hotlist_ui_pages, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(message_module.hotlist_ui_pages, "_render_rules_panel_in_message", _noop_render_rules_panel)

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)

    handled = asyncio.run(
        message_module._handle_pending_rule_input(
            text="drama",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )
    )

    assert handled is True
    assert patched == []
    assert sent == [(10, "⚠️ 规则更新失败：榜单订阅不存在，请重新打开热榜规则面板后再试")]


async def _noop_render_rules_panel(**_kwargs) -> None:
    return None
