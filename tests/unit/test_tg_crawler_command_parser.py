from __future__ import annotations

from tg_bot.common.parser_commands import parse_command


def test_crawler_commands_are_known_by_inbound_parser() -> None:
    assert parse_command("/crawler") == {"kind": "cmd", "cmd": "crawler", "args": []}
    assert parse_command("/csearch 中文字幕 4K") == {"kind": "cmd", "cmd": "csearch", "args": ["中文字幕", "4K"]}
    assert parse_command("/cdeliver 123456 115") == {"kind": "cmd", "cmd": "cdeliver", "args": ["123456", "115"]}


def test_legacy_crun_is_not_a_known_inbound_command() -> None:
    assert parse_command("/crun") is None
