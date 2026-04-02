from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


def test_parser_uses_live_parse_command_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser as m
    from tg_bot.common import parser_commands as command_module

    monkeypatch.setattr(command_module, "parse_command", lambda _text: {"kind": "cmd", "cmd": "live-v2"})

    out = m.parse_incoming_text("/start")

    assert out == {"kind": "cmd", "cmd": "live-v2"}


def test_parser_source_does_not_keep_static_parse_command_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parser_commands import parse_command" not in source
