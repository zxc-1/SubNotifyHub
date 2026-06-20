from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser_commands.py"


def test_parser_commands_bind_uses_live_parser_share_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser_commands as m
    from tg_bot.common import parser_share as share_module

    monkeypatch.setattr(share_module, "_extract_valid_share_urls", lambda _text: [])
    monkeypatch.setattr(share_module, "_clean_share_url", lambda _text: "clean-v2")

    out = m.parse_command("/bind 123 raw-token")

    assert out is not None
    assert out["kind"] == "url_sets"
    assert out["tmdb_id"] == 123
    assert out["share_urls"] == ["clean-v2"]


def test_parser_commands_bind_only_matches_exact_command() -> None:
    from tg_bot.common import parser_commands as m

    assert m.parse_command("/bindfoo 123 https://115.com/s/demo?password=abcd") is None


def test_parser_commands_source_does_not_keep_static_parser_share_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parser_share import _clean_share_url, _extract_valid_share_urls" not in source
