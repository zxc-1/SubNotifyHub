from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/app/parse_urls.py"


def _noop_logger():
    return SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )


def _load_parse_urls_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    class _Resp:
        status_code = 200
        text = "<a href='https://hdhive.com/tv/abc-123'>x</a>"

    core_http_module = ModuleType("core.http")

    async def _fake_get_http_client():
        return object()

    async def _fake_async_request_with_retry(*args, **kwargs):
        return _Resp()

    core_http_module.get_http_client = _fake_get_http_client
    core_http_module.async_request_with_retry = _fake_async_request_with_retry

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _noop_logger()

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(TELEGRA_TIMEOUT=6.0)

    url_patterns_module = ModuleType("tg_bot.common.url_patterns")
    url_patterns_module.extract_hdhive_url = lambda url: url if "hdhive.com" in str(url or "") else None

    parser_module = ModuleType("tg_bot.common.parser")

    parser_cloud115_module = ModuleType("tg_bot.common.parser_cloud115")
    parser_cloud115_module.extract_cloud115_offline_urls = lambda _text: []

    parser_share_module = ModuleType("tg_bot.common.parser_share")
    parser_share_module.resolve_page_share_urls = lambda *, html, plain_text: []
    parser_share_module.normalize_share_url_set = lambda urls: list(urls)

    parser_urls_module = ModuleType("tg_bot.common.parser_urls")
    parser_urls_module._extract_http_urls_with_context = lambda text: [("https://hdhive.com/tv/abc-123", {"source": str(text or "")})]

    parse_urls_module = ModuleType("tg_bot.app.parse_urls")
    parse_urls_module.__file__ = str(MODULE_PATH)
    parse_urls_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.http": core_http_module,
        "core.logging": logging_module,
        "ports.settings_provider": settings_provider_module,
        "tg_bot.common.url_patterns": url_patterns_module,
        "tg_bot.common.parser": parser_module,
        "tg_bot.common.parser_share": parser_share_module,
        "tg_bot.common.parser_cloud115": parser_cloud115_module,
        "tg_bot.common.parser_urls": parser_urls_module,
        "tg_bot.app.parse_urls": parse_urls_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), parse_urls_module.__dict__)
    return parse_urls_module, modules


def test_parse_urls_uses_live_hdhive_url_pattern_helper(monkeypatch) -> None:
    parse_urls_module, modules = _load_parse_urls_with_fake_modules(monkeypatch)

    modules["tg_bot.common.url_patterns"].extract_hdhive_url = lambda _url: "https://hdhive.com/tv/live-v2"

    share, offline, hdhive, tip = asyncio.run(
        parse_urls_module.resolve_telegra_and_normalize_url_sets(
            share_urls=[],
            telegra_urls=["https://telegra.ph/x"],
            offline_urls=[],
        )
    )

    assert share == []
    assert offline == []
    assert hdhive == ["https://hdhive.com/tv/live-v2"]
    assert tip is not None


def test_parse_urls_source_does_not_keep_static_hdhive_helper_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.common.url_patterns import extract_hdhive_url" not in source
