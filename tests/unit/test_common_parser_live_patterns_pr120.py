from __future__ import annotations

import re
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


def test_parser_exports_live_pattern_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser as m
    from tg_bot.common import patterns as patterns_module

    live_url_re = re.compile(r"URL_SLOT")
    live_tmdb_explicit_re = re.compile(r"TMDBX(\d+)")
    live_tmdb_re = re.compile(r"TMDBY(\d+)")

    monkeypatch.setattr(patterns_module, "URL_RE", live_url_re)
    monkeypatch.setattr(patterns_module, "TMDB_EXPLICIT_RE", live_tmdb_explicit_re)
    monkeypatch.setattr(patterns_module, "TMDB_RE", live_tmdb_re)

    assert m.URL_RE is live_url_re
    assert m.TMDB_EXPLICIT_RE is live_tmdb_explicit_re
    assert m.TMDB_RE is live_tmdb_re


def test_parser_uses_live_patterns_for_hint_text_and_tmdb(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import message_normalizer as message_normalizer_module
    from tg_bot.common import parser as m
    from tg_bot.common import parser_cloud115 as parser_cloud115_module
    from tg_bot.common import parser_share as parser_share_module
    from tg_bot.common import parser_urls as parser_urls_module
    from tg_bot.common import patterns as patterns_module
    from tg_bot.common import url_patterns as url_patterns_module

    live_url_re = re.compile(r"URL_SLOT")
    live_tmdb_explicit_re = re.compile(r"TMDBX(\d+)")
    live_tmdb_re = re.compile(r"TMDBY(\d+)")

    monkeypatch.setattr(patterns_module, "URL_RE", live_url_re)
    monkeypatch.setattr(patterns_module, "TMDB_EXPLICIT_RE", live_tmdb_explicit_re)
    monkeypatch.setattr(patterns_module, "TMDB_RE", live_tmdb_re)

    monkeypatch.setattr(message_normalizer_module, "normalize_message_text", lambda text: text)
    monkeypatch.setattr(parser_urls_module, "_extract_telegra_urls", lambda _text: [])
    monkeypatch.setattr(parser_urls_module, "_extract_http_urls_with_context", lambda _raw: [])
    monkeypatch.setattr(parser_share_module, "_extract_valid_share_urls", lambda _text: ["https://115.com/s/abcd"])
    monkeypatch.setattr(parser_share_module, "_clean_hint_text", lambda text: text.strip())
    monkeypatch.setattr(parser_share_module, "_clean_hint_text_raw", lambda text: text.strip())
    monkeypatch.setattr(parser_cloud115_module, "extract_cloud115_offline_urls", lambda _text: [])
    monkeypatch.setattr(url_patterns_module, "extract_hdhive_url", lambda _url: "")

    out = m.parse_incoming_text("URL_SLOT The Title TMDBX2468")

    assert out["kind"] == "url_sets"
    assert out["hint_text"] == "The Title"
    assert out["hint_text_raw"] == "\nThe Title"
    assert out["tmdb_id"] == 2468


def test_parser_source_does_not_keep_static_pattern_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .patterns import TMDB_EXPLICIT_RE, TMDB_RE, URL_RE" not in source


def test_parser_share_source_does_not_keep_broad_exception_for_pure_cleanup_paths() -> None:
    source = (Path(__file__).resolve().parents[2] / "tg_bot/common/parser_share.py").read_text(encoding="utf-8")

    assert "except Exception:\n        biz.detail(\n            \"ℹ️ HTML 实体解码失败" not in source
    assert "except Exception:\n        biz.detail(\n            \"ℹ️ 分享链接包装符清理失败" not in source
    assert "except Exception:\n        biz.detail(\n            \"ℹ️ 分享链接尾部清理失败" not in source
