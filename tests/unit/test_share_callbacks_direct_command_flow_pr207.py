from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tg_bot.features.share import callback_compat

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/share/callback_compat.py"


def test_share_callbacks_command_wrappers_use_live_command_flow_module(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    live_command_flow = ModuleType("tg_bot.features.share.command_flow")

    async def _live_run_map_command(*args, **kwargs):
        calls.append(("map", args, kwargs))

    async def _live_run_unbind_command(*args, **kwargs):
        calls.append(("unbind", args, kwargs))

    live_command_flow.run_map_command = _live_run_map_command
    live_command_flow.run_unbind_command = _live_run_unbind_command

    monkeypatch.setitem(sys_modules, "tg_bot.features.share.command_flow", live_command_flow)

    assert asyncio.run(callback_compat.run_map_command(1, ["a"])) is None
    assert asyncio.run(callback_compat.run_unbind_command(2, ["b"])) is None

    assert [name for name, *_rest in calls] == ["map", "unbind"]
    assert calls[0][1] == (1, ["a"])
    assert calls[1][1] == (2, ["b"])
    assert calls[0][2] == {}
    assert calls[1][2] == {}


def test_share_callbacks_source_does_not_keep_static_command_flow_import() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from .command_flow import run_map_command, run_unbind_command" not in source
    assert 'import_module("tg_bot.features.share.command_flow")' in source
    assert "return await _command_flow_module().run_map_command(*args, **kwargs)" in source
    assert "return await _command_flow_module().run_unbind_command(*args, **kwargs)" in source
