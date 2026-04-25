from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/hotlist/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_hotlist_package_preview_exports_use_direct_live_ui_pages_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    package = ModuleType("tg_bot.features.hotlist")
    package.__file__ = str(PACKAGE_PATH)
    package.__package__ = "tg_bot.features.hotlist"
    package.__path__ = []  # type: ignore[attr-defined]

    stale_views = ModuleType("tg_bot.features.hotlist.views")

    async def _stale_preview(**_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 stale hotlist.views.show_hotlist_preview")

    def _stale_match(_url):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 stale hotlist.views.is_douban_hotlist_url")

    stale_views.show_hotlist_preview = _stale_preview
    stale_views.is_douban_hotlist_url = _stale_match

    live_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")

    async def _live_preview(**kwargs):  # type: ignore[no-untyped-def]
        return ("live-preview", kwargs["url"], kwargs["chat_type"])

    def _live_match(url):  # type: ignore[no-untyped-def]
        return url.startswith("https://movie.douban.com/")

    live_ui_pages.show_hotlist_preview = _live_preview
    live_ui_pages.is_douban_hotlist_url = _live_match

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": package,
        "tg_bot.features.hotlist.views": stale_views,
        "tg_bot.features.hotlist.ui_pages": live_ui_pages,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package.views = stale_views
    package.ui_pages = live_ui_pages

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package.__dict__)

    assert asyncio.run(
        package.show_hotlist_preview(
            chat_id=1,
            user_id=2,
            chat_type="private",
            url="https://movie.douban.com/chart",
            message_id=3,
        )
    ) == ("live-preview", "https://movie.douban.com/chart", "private")
    assert package.is_douban_hotlist_url("https://movie.douban.com/top250") is True


def test_hotlist_package_source_does_not_keep_views_helper_for_preview_exports() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.hotlist.views")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source


def test_hotlist_rules_page_source_uses_comma_only_keyword_and_tag_guidance() -> None:
    rules_page_source = (
        ROOT / "tg_bot/features/hotlist/rules_page.py"
    ).read_text(encoding="utf-8")

    assert "说明：输入文本来设置（逗号/空格分隔）。" not in rules_page_source
    assert rules_page_source.count("说明：输入文本来设置（多个请用逗号分隔，支持中文逗号/分号）。") == 2
