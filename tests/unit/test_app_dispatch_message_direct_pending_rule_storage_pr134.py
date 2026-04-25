from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.test_app_dispatch_message_live_helpers_pr106 import _load_dispatch_message_with_fake_helper_modules

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


def test_dispatch_message_pending_rule_input_uses_direct_storage_submodule(monkeypatch) -> None:
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    seen: list[str] = []
    sent: list[tuple[int, str]] = []
    sys_modules = __import__("sys").modules

    storage_pkg = ModuleType("tg_bot.storage")
    tables_pkg = ModuleType("tg_bot.storage.tables")
    tables_pkg.__path__ = []  # type: ignore[attr-defined]
    pending_rule_input_module = ModuleType("tg_bot.storage.tables.pending_rule_input")

    def _stale_get_pending_rule_input(*, chat_id: int, user_id: int):
        seen.append("stale-get")
        return {
            "owner_chat_id": 99,
            "list_key": "hk",
            "list_url": "https://example.com/list",
            "chat_type": "private",
            "message_id": 0,
            "panel_token": "",
            "field": "kw_white",
        }

    def _stale_delete_pending_rule_input(*, chat_id: int, user_id: int):
        seen.append("stale-delete")
        return 1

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

    storage_pkg.get_pending_rule_input = _stale_get_pending_rule_input
    storage_pkg.delete_pending_rule_input = _stale_delete_pending_rule_input
    pending_rule_input_module.get_pending_rule_input = _live_get_pending_rule_input
    pending_rule_input_module.delete_pending_rule_input = _live_delete_pending_rule_input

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

    async def _render_rules_panel_in_message(**kwargs):
        seen.append("render")

    hotlist_ui_pages_module._render_rules_panel_in_message = _render_rules_panel_in_message

    for name, module in {
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": tables_pkg,
        "tg_bot.storage.tables.pending_rule_input": pending_rule_input_module,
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
    assert seen == ["live-get", "live-delete"]
    assert sent == [(10, "已取消输入")]


def test_dispatch_message_source_does_not_keep_storage_package_root_import_for_pending_rule_input() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import delete_pending_rule_input, get_pending_rule_input" not in source
    assert "from tg_bot.storage import delete_pending_rule_input" not in source


def test_dispatch_message_pending_rule_invalid_year_input_keeps_existing_rules(monkeypatch) -> None:
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []
    sys_modules = __import__("sys").modules
    message_module._delete_pending_rule_input = lambda **_kwargs: 1

    message_module._get_pending_rule_input = lambda **_kwargs: {
        "owner_chat_id": 99,
        "list_key": "hk",
        "list_url": "https://example.com/list",
        "chat_type": "private",
        "message_id": 0,
        "panel_token": "",
        "field": "year_range",
    }

    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_rules_module = ModuleType("douban_hotlist.rules")
    douban_rules_module.normalize_keywords = lambda text: [text]
    douban_rules_module.read_auto_rules = lambda filters: dict(filters.get("auto_rules") or {})
    douban_store_module = ModuleType("douban_hotlist.store")
    douban_store_module.get_subscription = lambda **kwargs: {"filters": {"auto_rules": {"year_min": 2020, "year_max": 2024}}}
    douban_store_module.patch_subscription_filters = lambda **kwargs: patched.append(kwargs)
    douban_utils_module = ModuleType("douban_hotlist.utils")
    douban_utils_module.canonical_list_url = lambda list_key: f"https://example.com/{list_key}"

    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_ui_pages_module = ModuleType("tg_bot.features.hotlist.ui_pages")
    hotlist_ui_pages_module._owner_chat_id = lambda chat_id: chat_id

    async def _render_rules_panel_in_message(**kwargs):
        return None

    hotlist_ui_pages_module._render_rules_panel_in_message = _render_rules_panel_in_message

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
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []
    sys_modules = __import__("sys").modules
    message_module._delete_pending_rule_input = lambda **_kwargs: 1

    message_module._get_pending_rule_input = lambda **_kwargs: {
        "owner_chat_id": 99,
        "list_key": "hk",
        "list_url": "https://example.com/list",
        "chat_type": "private",
        "message_id": 0,
        "panel_token": "",
        "field": "year_range",
    }

    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_rules_module = ModuleType("douban_hotlist.rules")
    douban_rules_module.normalize_keywords = lambda text: [text]
    douban_rules_module.read_auto_rules = lambda filters: dict(filters.get("auto_rules") or {})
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

    async def _render_rules_panel_in_message(**kwargs):
        return None

    hotlist_ui_pages_module._render_rules_panel_in_message = _render_rules_panel_in_message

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
        }
    ]
    assert sent == [(10, "✅ 已更新规则")]


def test_dispatch_message_pending_rule_missing_subscription_reports_not_found(monkeypatch) -> None:
    message_module, _modules = _load_dispatch_message_with_fake_helper_modules(monkeypatch)
    sent: list[tuple[int, str]] = []
    patched: list[dict] = []
    sys_modules = __import__("sys").modules
    message_module._delete_pending_rule_input = lambda **_kwargs: 1

    message_module._get_pending_rule_input = lambda **_kwargs: {
        "owner_chat_id": 99,
        "list_key": "hk",
        "list_url": "https://example.com/list",
        "chat_type": "private",
        "message_id": 0,
        "panel_token": "",
        "field": "kw_white",
    }

    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_rules_module = ModuleType("douban_hotlist.rules")
    douban_rules_module.normalize_keywords = lambda text: [text]
    douban_rules_module.read_auto_rules = lambda filters: dict(filters.get("auto_rules") or {})
    douban_store_module = ModuleType("douban_hotlist.store")
    douban_store_module.get_subscription = lambda **kwargs: None
    douban_store_module.patch_subscription_filters = lambda **kwargs: patched.append(kwargs)
    douban_utils_module = ModuleType("douban_hotlist.utils")
    douban_utils_module.canonical_list_url = lambda list_key: f"https://example.com/{list_key}"

    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_ui_pages_module = ModuleType("tg_bot.features.hotlist.ui_pages")
    hotlist_ui_pages_module._owner_chat_id = lambda chat_id: chat_id

    async def _render_rules_panel_in_message(**kwargs):
        return None

    hotlist_ui_pages_module._render_rules_panel_in_message = _render_rules_panel_in_message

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
    assert patched == []
    assert sent == [(10, "⚠️ 规则更新失败：榜单订阅不存在，请重新打开热榜规则面板后再试")]
