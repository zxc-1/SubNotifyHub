from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest


MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser_share.py"


def test_parser_share_keeps_dependency_boundary_small() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert source.count("import_module(") <= 3


def test_parser_share_keeps_share115_import_owner_centralized() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert source.count("from integrations.share115 import") <= 2
    assert "def _merge_multiline_share_passwords" in source
    assert "def _attach_single_share_password_hint" in source
    assert "def _load_share115_module" in source


def test_clean_share_url_does_not_depend_on_message_normalizer_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import parser_share as m
    from tg_bot.common import parser_urls as parser_urls_module

    monkeypatch.setattr(parser_urls_module, "_URL_TRAIL_CHARS", "~")
    monkeypatch.setattr(m, "_message_normalizer_module", lambda: (_ for _ in ()).throw(RuntimeError("normalizer boom")))

    assert m._clean_share_url("https://115.com/s/abcd~~~") == "https://115.com/s/abcd"


def test_clean_hint_text_does_not_depend_on_patterns_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.common import message_normalizer as message_normalizer_module
    from tg_bot.common import parser_share as m

    monkeypatch.setattr(message_normalizer_module, "clean_hint_text", lambda text: text.strip() + "|ok")
    monkeypatch.setattr(m, "_patterns_module", lambda: (_ for _ in ()).throw(RuntimeError("patterns boom")))

    assert m._clean_hint_text("  abc  ") == "abc|ok"


def test_normalize_share_url_set_falls_back_when_share115_helper_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tg_bot.common import parser_share as m

    monkeypatch.setattr(
        m,
        "_load_share115_module",
        lambda: SimpleNamespace(
            build_share_url=lambda sc, rc=None, host=None: f"https://115.com/s/{sc}" + (f"?password={rc}" if rc else ""),
            parse_share_url=lambda url: ((url.split("/s/", 1)[1].split("?", 1)[0] if "/s/" in url else None), None),
        ),
    )

    assert m.normalize_share_url_set(["https://115.com/s/abcd", "https://115.com/s/efgh"]) == [
        "https://115.com/s/abcd",
        "https://115.com/s/efgh",
    ]
