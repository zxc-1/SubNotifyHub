from __future__ import annotations

from pathlib import Path

import pytest

MESSAGE_NORMALIZER_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/message_normalizer.py"
PARSER_SHARE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser_share.py"


def test_message_normalizer_normalize_text_does_not_delegate_to_parser_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tg_bot.common import message_normalizer as m
    from tg_bot.common import parser_urls as urls_module

    def _boom(_text: str) -> str:
        raise AssertionError("normalize_message_text 应由 message_normalizer 自己持有")

    monkeypatch.setattr(urls_module, "_normalize_for_extract", _boom)

    assert m.normalize_message_text("A\u200b\r\nB\tC") == "A  B C"


def test_message_normalizer_source_does_not_keep_parser_urls_owner() -> None:
    source = MESSAGE_NORMALIZER_PATH.read_text(encoding="utf-8")

    assert "_parser_urls_module()._normalize_for_extract" not in source


def test_parser_share_source_does_not_keep_direct_parser_urls_normalize_call() -> None:
    source = PARSER_SHARE_PATH.read_text(encoding="utf-8")

    assert "_parser_urls_module()._normalize_for_extract" not in source


def test_clean_hint_text_raw_can_preserve_structural_blank_lines() -> None:
    from tg_bot.common.message_normalizer import clean_hint_text_raw

    text = "\n\n🎥 斗牛 (2009)"

    assert clean_hint_text_raw(text, preserve_structural_blanks=True) == "\n🎥 斗牛 2009"
