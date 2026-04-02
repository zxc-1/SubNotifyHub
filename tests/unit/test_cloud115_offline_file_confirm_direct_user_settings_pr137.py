from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.test_cloud115_offline_file_confirm_live_prefix_pr81 import (
    _load_offline_file_confirm_with_fake_modules,
)

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_file_confirm.py"


def test_offline_file_confirm_uses_direct_user_settings_submodule(monkeypatch) -> None:
    offline_file_confirm, service = _load_offline_file_confirm_with_fake_modules(monkeypatch)
    seen: list[str] = []
    edited: list[tuple[int, int, str]] = []
    sys_modules = __import__("sys").modules

    storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    user_settings_module = ModuleType("tg_bot.storage.tables.user_settings")

    def _stale_get_lixian_dir_pick_mode(_user_id: int) -> str:
        seen.append("stale-mode")
        return "default"

    def _live_get_lixian_dir_pick_mode(_user_id: int) -> str:
        seen.append("live-mode")
        return "ask"

    async def _fake_edit_message(chat_id: int, message_id: int, text: str) -> None:
        edited.append((chat_id, message_id, text))

    async def _fake_start_offdir_picker(**kwargs) -> None:
        seen.append(f"picker:{kwargs['edit_message_id']}")

    sys_modules["tg_bot.storage"].get_lixian_dir_pick_mode = _stale_get_lixian_dir_pick_mode
    user_settings_module.get_lixian_dir_pick_mode = _live_get_lixian_dir_pick_mode
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables", storage_tables_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables.user_settings", user_settings_module)

    offline_file_confirm.tg_edit_message = _fake_edit_message
    sys_modules["tg_bot.features.cloud115.offdir_picker"].start_offdir_picker = _fake_start_offdir_picker

    asyncio.run(
        offline_file_confirm._submit_offline_with_placeholder(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            message_id=30,
        )
    )

    assert seen == ["live-mode", "picker:30"]
    assert edited == [(10, 30, "📥 ⏳ 已收到 1 条离线任务，正在加载目录…")]


def test_offline_file_confirm_source_does_not_keep_storage_package_root_get_lixian_dir_pick_mode_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import get_lixian_dir_pick_mode" not in source
