from __future__ import annotations

from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser_share.py"


class _FakeShareRe:
    def findall(self, text: str) -> list[str]:
        if text == "use-live-share-pattern":
            return ["115.com/s/abcd"]
        return []


def test_parser_share_uses_live_parser_urls_trail_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser_share as m
    from tg_bot.common import parser_urls as parser_urls_module

    monkeypatch.setattr(parser_urls_module, "_URL_TRAIL_CHARS", "~")

    assert m._clean_share_url("https://115.com/s/abcd~~~") == "https://115.com/s/abcd"


def test_parser_share_uses_live_share_pattern_and_exports(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser_share as m
    from tg_bot.common import patterns as patterns_module

    live_share_re = _FakeShareRe()
    monkeypatch.setattr(patterns_module, "SHARE_RE", live_share_re)

    out = m._extract_valid_share_urls("use-live-share-pattern")

    assert out == ["https://115.com/s/abcd"]
    assert m.SHARE_RE is live_share_re


def test_parser_share_exports_live_url_trail_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser_share as m
    from tg_bot.common import parser_urls as parser_urls_module

    monkeypatch.setattr(parser_urls_module, "_URL_TRAIL_CHARS", "~")

    assert m._URL_TRAIL_CHARS == "~"


def test_parser_share_source_does_not_keep_static_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parser_urls import _URL_TRAIL_CHARS" not in source
    assert "from .patterns import SHARE_RE" not in source
