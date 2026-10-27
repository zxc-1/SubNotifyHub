from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.cloud115_package_stub_support import install_cloud115_eager_sibling_fakes

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_package_view_wrappers_use_direct_live_view_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    stale_views = ModuleType("tg_bot.features.cloud115.views")

    async def _stale_view(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.views facade")

    stale_views.start_offdir_picker = _stale_view
    stale_views._start_dir_browser = _stale_view

    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")

    async def _live_start_dir_browser(chat_id, user_id, *, edit_message_id=None):
        return ("live-dir-browser", chat_id, user_id, edit_message_id)

    async def _live_start_offdir_picker(chat_id, user_id, urls, *, edit_message_id=None):
        return ("live-offdir-picker", chat_id, user_id, list(urls), edit_message_id)

    live_dir_browser._start_dir_browser = _live_start_dir_browser
    live_offdir_picker.start_offdir_picker = _live_start_offdir_picker

    package_module = ModuleType("tg_bot.features.cloud115")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.cloud115"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.views = stale_views
    package_module.dir_browser = ModuleType("stale_dir_browser_alias")
    package_module.offdir_picker = ModuleType("stale_offdir_picker_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.views", stale_views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", live_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offdir_picker", live_offdir_picker)

    install_cloud115_eager_sibling_fakes(monkeypatch)
    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module.start_offdir_picker(4, 5, ["u2"], edit_message_id=6)) == (
        "live-offdir-picker",
        4,
        5,
        ["u2"],
        6,
    )
    assert asyncio.run(package_module._start_dir_browser(16, 17, edit_message_id=18)) == (
        "live-dir-browser",
        16,
        17,
        18,
    )


def test_cloud115_package_source_does_not_keep_views_helper_for_view_wrappers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.views")' not in source
    assert "from tg_bot.features.cloud115.dir_browser import _start_dir_browser as _start_dir_browser_impl" in source
    assert "from tg_bot.features.cloud115.offdir_picker import start_offdir_picker as _start_offdir_picker" in source
    assert "return await _start_offdir_picker(" in source
    assert "return await _start_dir_browser_impl(" in source
