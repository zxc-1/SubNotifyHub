from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from tg_bot.features.share import callback_compat

ROOT = Path(__file__).resolve().parents[2]


def test_callbacks_exposes_live_cb_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules
    pick_ui = ModuleType("tg_bot.common.pick_ui")
    pick_ui.CB_PREFIX = "tgp:live:"
    monkeypatch.setitem(sys_modules, "tg_bot.common.pick_ui", pick_ui)

    assert callback_compat.CB_PREFIX == "tgp:live:"


def test_callbacks_sync_canonical_helpers_use_live_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules

    share_format = ModuleType("tg_bot.features.share.share_format")
    share_format._to_int = lambda value: 700 + int(value)

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(NAME="live-settings")

    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_format", share_format)
    monkeypatch.setitem(sys_modules, "ports.settings_provider", settings_provider)

    assert callback_compat._to_int("5") == 705
    assert callback_compat.get_settings().NAME == "live-settings"


@pytest.mark.asyncio
async def test_callbacks_async_canonical_helpers_use_live_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, str]] = []

    async def fake_answer(callback_id: str, text: str) -> str:
        calls.append((callback_id, text))
        return "ok"

    tg_api = ModuleType("ports.tg_bot_api")
    tg_api.tg_answer_callback = fake_answer
    monkeypatch.setitem(sys_modules, "ports.tg_bot_api", tg_api)

    assert await callback_compat.tg_answer_callback("cb-1", "已收到") == "ok"
    assert calls == [("cb-1", "已收到")]


@pytest.mark.asyncio
async def test_callbacks_handle_share_link_uses_live_share_usecase(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules

    async def fake_handle_share_link(*args, **kwargs):  # type: ignore[no-untyped-def]
        return {"args": args, "kwargs": kwargs, "source": "live-usecase"}

    share_usecase = ModuleType("tg_bot.features.share.share_usecase")
    share_usecase.handle_share_link = fake_handle_share_link
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_usecase", share_usecase)

    result = await callback_compat.handle_share_link(42, 1001, "https://115.com/s/demo", season=1)

    assert result == {
        "args": (42, 1001, "https://115.com/s/demo"),
        "kwargs": {"season": 1},
        "source": "live-usecase",
    }


def test_callbacks_source_does_not_keep_service_facade_import() -> None:
    source = (ROOT / "tg_bot/features/share/callback_compat.py").read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("tg_bot.common.pick_ui")' in source
    assert 'import_module("tg_bot.features.share.share_format")' in source
    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.features.share.share_usecase")' in source
