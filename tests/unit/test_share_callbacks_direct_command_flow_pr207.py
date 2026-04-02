from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tg_bot.features.share import callbacks

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/share/callbacks.py"


def test_share_callbacks_command_wrappers_use_live_command_flow_module(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    async def _stale_run_map_command(*_args, **_kwargs):
        raise AssertionError("不应继续命中 callbacks.run_map_command 静态绑定")

    async def _stale_run_unbind_command(*_args, **_kwargs):
        raise AssertionError("不应继续命中 callbacks.run_unbind_command 静态绑定")

    live_command_flow = ModuleType("tg_bot.features.share.command_flow")

    async def _live_run_map_command(*args, **kwargs):
        calls.append(("map", args, kwargs))

    async def _live_run_unbind_command(*args, **kwargs):
        calls.append(("unbind", args, kwargs))

    live_command_flow.run_map_command = _live_run_map_command
    live_command_flow.run_unbind_command = _live_run_unbind_command

    monkeypatch.setattr(callbacks, "run_map_command", _stale_run_map_command, raising=False)
    monkeypatch.setattr(callbacks, "run_unbind_command", _stale_run_unbind_command, raising=False)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.command_flow", live_command_flow)

    asyncio.run(callbacks.handle_cmd_map(1, ["a"]))
    asyncio.run(callbacks.handle_cmd_unbind(2, ["b"]))

    assert [name for name, *_rest in calls] == ["map", "unbind"]
    assert calls[0][1] == (1, ["a"])
    assert calls[0][2].keys() == {"logger"}
    assert calls[1][1] == (2, ["b"])
    assert calls[1][2].keys() == {"logger"}


def test_share_callbacks_source_does_not_keep_static_command_flow_import() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from .command_flow import run_map_command, run_unbind_command" not in source
    assert 'import_module("tg_bot.features.share.command_flow")' in source
    assert "await _command_flow_module().run_map_command(chat_id, args, logger=biz)" in source
    assert "await _command_flow_module().run_unbind_command(chat_id, args, logger=biz)" in source
