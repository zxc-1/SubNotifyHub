from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


def test_parser_uses_live_offline_extract_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser as m
    from tg_bot.common import parser_cloud115 as offline_module

    monkeypatch.setattr(offline_module, "extract_cloud115_offline_urls", lambda _text: ["offline-v2"])

    out = m.parse_incoming_text("magnet:?xt=urn:btih:abc")

    assert out["kind"] == "url_sets"
    assert out["offline_urls"] == ["offline-v2"]


def test_parser_source_does_not_keep_static_offline_extract_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parser_cloud115 import extract_cloud115_offline_urls" not in source
