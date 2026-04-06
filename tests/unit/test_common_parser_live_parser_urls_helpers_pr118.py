from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


def test_parser_uses_live_parser_urls_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import message_normalizer as normalizer_module
    from tg_bot.common import parser as m
    from tg_bot.common import parser_share as share_module
    from tg_bot.common import parser_urls as urls_module

    monkeypatch.setattr(normalizer_module, "normalize_message_text", lambda _text: "normalized-live")
    monkeypatch.setattr(urls_module, "_extract_telegra_urls", lambda _text: ["https://telegra.ph/live-v2"])
    monkeypatch.setattr(urls_module, "_extract_http_urls_with_context", lambda _raw: [("https://example.com/live", {"title": "ctx"})])
    monkeypatch.setattr(share_module, "_extract_valid_share_urls", lambda text: ["https://115.com/s/live-v2"] if text == "normalized-live" else [])

    out = m.parse_incoming_text("raw input")

    assert out["kind"] == "url_sets"
    assert out["share_urls"] == ["https://115.com/s/live-v2"]
    assert out["telegra_urls"] == ["https://telegra.ph/live-v2"]
    assert out["http_other_urls"] == ["https://example.com/live"]


def test_parser_source_does_not_keep_static_parser_urls_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parser_urls import _extract_http_urls_with_context, _extract_telegra_urls, _normalize_for_extract" not in source
