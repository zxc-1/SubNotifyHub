from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


def test_parser_uses_live_parser_share_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser as m
    from tg_bot.common import parser_share as share_module

    monkeypatch.setattr(share_module, "_extract_valid_share_urls", lambda _text: ["https://115.com/s/live-v2"])

    assert m._extract_valid_share_urls("raw-share") == ["https://115.com/s/live-v2"]

    out = m.parse_incoming_text("raw-share")

    assert out["kind"] == "url_sets"
    assert out["share_urls"] == ["https://115.com/s/live-v2"]


def test_parser_source_does_not_keep_static_parser_share_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parser_share import (" not in source
