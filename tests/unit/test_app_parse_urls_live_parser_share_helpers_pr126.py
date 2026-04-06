from __future__ import annotations

import asyncio
import sys
from types import ModuleType

from tests.unit.test_app_parse_urls_live_hdhive_helper_pr111 import (
    MODULE_PATH,
    _load_parse_urls_with_fake_modules,
)


def test_parse_urls_uses_live_parser_share_helpers(monkeypatch) -> None:
    parse_urls_module, _modules = _load_parse_urls_with_fake_modules(monkeypatch)

    parser_share_module = ModuleType("tg_bot.common.parser_share")
    calls: list[tuple[str, object]] = []

    def _resolve_page_share_urls(*, html: str, plain_text: str) -> list[str]:
        calls.append(("resolve", (html, plain_text)))
        return ["https://115.com/s/from-share-helper?password=pppp"]

    def _normalize_share_url_set(urls: list[str]) -> list[str]:
        calls.append(("normalize", list(urls)))
        return ["https://115.com/s/final-share?password=zzzz"]

    parser_share_module.resolve_page_share_urls = _resolve_page_share_urls
    parser_share_module.normalize_share_url_set = _normalize_share_url_set
    monkeypatch.setitem(sys.modules, "tg_bot.common.parser_share", parser_share_module)

    share, offline, hdhive, tip = asyncio.run(
        parse_urls_module.resolve_telegra_and_normalize_url_sets(
            share_urls=["https://115.com/s/base-share"],
            telegra_urls=["https://telegra.ph/x"],
            offline_urls=[],
        )
    )

    assert share == ["https://115.com/s/final-share?password=zzzz"]
    assert offline == []
    assert hdhive == ["https://hdhive.com/tv/abc-123"]
    assert tip is None
    assert [name for name, _payload in calls] == ["resolve", "normalize", "normalize"]


def test_parse_urls_source_does_not_keep_local_share_heuristics() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "def _dedup_share_urls_prefer_password" not in source
    assert "pick_share_host_from_url" not in source
    assert "pwd_hint" not in source
