from __future__ import annotations

import asyncio

from tests.unit.test_app_parse_urls_live_hdhive_helper_pr111 import (
    MODULE_PATH,
    _load_parse_urls_with_fake_modules,
)


def test_parse_urls_uses_live_telegra_helpers_from_module_globals(monkeypatch) -> None:
    parse_urls_module, _modules = _load_parse_urls_with_fake_modules(monkeypatch)

    parse_urls_module._extract_valid_share_urls = lambda _text: ["https://115.com/s/live-v2?password=pppp"]
    parse_urls_module.extract_cloud115_offline_urls = lambda _text: ["magnet:?xt=urn:btih:live-v2"]
    parse_urls_module._extract_http_urls_with_context = lambda _text: [("https://hdhive.com/tv/live-v2", {"source": "module-globals"})]

    share, offline, hdhive, tip = asyncio.run(
        parse_urls_module.resolve_telegra_and_normalize_url_sets(
            share_urls=[],
            telegra_urls=["https://telegra.ph/x"],
            offline_urls=[],
        )
    )

    assert share == ["https://115.com/s/live-v2?password=pppp"]
    assert offline == ["magnet:?xt=urn:btih:live-v2"]
    assert hdhive == ["https://hdhive.com/tv/live-v2"]
    assert tip is None


def test_parse_urls_source_does_not_keep_static_telegra_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..common.parser import _extract_valid_share_urls" not in source
    assert "from ..common.parser_cloud115 import extract_cloud115_offline_urls" not in source
    assert "from ..common.parser_urls import _extract_http_urls_with_context" not in source
