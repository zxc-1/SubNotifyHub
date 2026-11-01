from __future__ import annotations

import importlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser.py"


@pytest.fixture(autouse=True)
def _restore_parser_after_live_pattern_tests(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    yield
    # monkeypatch 由 tests/conftest.py 的 autouse _isolate_state 最先创建，按 LIFO 它的 undo 晚于这里。
    # 不先 undo 就 reload，parser 会重新绑定仍被替换的假正则（TMDBX / URL_SLOT），污染同一 worker 的后续用例
    # （xdist 下 tests/unit/tg_bot/test_parser_corpus.py 偶发 tmdb_id=None）。
    monkeypatch.undo()
    from tg_bot.common import parser as parser_module

    importlib.reload(parser_module)


def _reload_parser_with_live_patterns(
    monkeypatch: pytest.MonkeyPatch,
    *,
    url_re: re.Pattern[str],
    tmdb_explicit_re: re.Pattern[str],
    tmdb_re: re.Pattern[str],
):
    from tg_bot.common import parser as parser_module
    from tg_bot.common import patterns as patterns_module

    monkeypatch.setattr(patterns_module, "URL_RE", url_re)
    monkeypatch.setattr(patterns_module, "TMDB_EXPLICIT_RE", tmdb_explicit_re)
    monkeypatch.setattr(patterns_module, "TMDB_RE", tmdb_re)

    return importlib.reload(parser_module)


def test_parser_explicit_re_exports_follow_canonical_patterns_owner_after_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    live_url_re = re.compile(r"URL_SLOT")
    live_tmdb_explicit_re = re.compile(r"TMDBX(\d+)")
    live_tmdb_re = re.compile(r"TMDBY(\d+)")

    m = _reload_parser_with_live_patterns(
        monkeypatch,
        url_re=live_url_re,
        tmdb_explicit_re=live_tmdb_explicit_re,
        tmdb_re=live_tmdb_re,
    )

    assert m.URL_RE is live_url_re
    assert m.TMDB_EXPLICIT_RE is live_tmdb_explicit_re
    assert m.TMDB_RE is live_tmdb_re


def test_parser_uses_reloaded_live_patterns_for_hint_text_and_tmdb(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import message_normalizer as message_normalizer_module
    from tg_bot.common import parser_cloud115 as parser_cloud115_module
    from tg_bot.common import parser_share as parser_share_module
    from tg_bot.common import parser_urls as parser_urls_module
    from tg_bot.common import url_patterns as url_patterns_module

    live_url_re = re.compile(r"URL_SLOT")
    live_tmdb_explicit_re = re.compile(r"TMDBX(\d+)")
    live_tmdb_re = re.compile(r"TMDBY(\d+)")

    m = _reload_parser_with_live_patterns(
        monkeypatch,
        url_re=live_url_re,
        tmdb_explicit_re=live_tmdb_explicit_re,
        tmdb_re=live_tmdb_re,
    )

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

    assert "from tg_bot.common.patterns import TMDB_EXPLICIT_RE, TMDB_RE, URL_RE" in source


def test_parser_share_source_does_not_keep_broad_exception_for_pure_cleanup_paths() -> None:
    source = (Path(__file__).resolve().parents[2] / "tg_bot/common/parser_share.py").read_text(encoding="utf-8")

    assert 'except Exception:\n        biz.detail(\n            "ℹ️ HTML 实体解码失败' not in source
    assert 'except Exception:\n        biz.detail(\n            "ℹ️ 分享链接包装符清理失败' not in source
    assert 'except Exception:\n        biz.detail(\n            "ℹ️ 分享链接尾部清理失败' not in source


def test_parser_share_uses_live_message_normalizer_owner_in_password_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import message_normalizer as message_normalizer_module
    from tg_bot.common import parser_share as m

    calls: list[str] = []

    def _normalize(text: str) -> str:
        calls.append(text)
        return text

    monkeypatch.setattr(message_normalizer_module, "normalize_message_text", _normalize)

    class _Deps:
        @staticmethod
        def build_share_url(share_code: str, receive_code: str | None, host: str | None = None) -> str:
            del host
            if receive_code:
                return f"https://115.com/s/{share_code}?password={receive_code}"
            return f"https://115.com/s/{share_code}"

        @staticmethod
        def parse_share_url(url: str) -> tuple[str | None, str | None]:
            prefix = "https://115.com/s/"
            if not url.startswith(prefix):
                return None, None
            tail = url[len(prefix) :]
            share_code, _, query = tail.partition("?password=")
            return share_code or None, query or None

    monkeypatch.setattr(m, "_load_share115_module", lambda: _Deps)
    monkeypatch.setattr(m, "_extract_valid_share_urls", lambda _text: ["https://115.com/s/sw1111111"])

    out = m._merge_multiline_share_passwords(
        raw_text="https://115.com/s/sw1111111\n提取码:a111",
        share_urls=["https://115.com/s/sw1111111"],
    )

    assert out == ["https://115.com/s/sw1111111?password=a111"]
    assert calls == ["https://115.com/s/sw1111111", "提取码:a111"]
