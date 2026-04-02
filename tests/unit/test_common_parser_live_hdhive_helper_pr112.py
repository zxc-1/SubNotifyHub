from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


def test_parser_uses_live_hdhive_url_pattern_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser as m
    from tg_bot.common import url_patterns as patterns

    monkeypatch.setattr(
        patterns,
        "extract_hdhive_url",
        lambda text: "https://hdhive.com/movie/live-v2" if "hdhive.com" in str(text or "") else None,
    )

    out = m.parse_incoming_text("https://hdhive.com/movie/abc-123 https://example.com/a")

    assert out["kind"] == "url_sets"
    assert out["hdhive_urls"] == ["https://hdhive.com/movie/live-v2"]
    assert out["http_other_urls"] == ["https://example.com/a"]


def test_parser_source_does_not_keep_static_hdhive_helper_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .url_patterns import extract_hdhive_url" not in source
