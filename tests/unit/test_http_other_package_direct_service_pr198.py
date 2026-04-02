from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/http_other/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_http_other_package_summary_uses_direct_live_handlers_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    live_handlers = ModuleType("tg_bot.features.http_other.handlers")

    async def _live_send_http_other_summary(*args, **kwargs):
        return ("live-summary", args, kwargs)

    live_handlers.send_http_other_summary = _live_send_http_other_summary

    live_service = ModuleType("tg_bot.features.http_other.service")

    async def _unexpected_live_send_http_other_summary(*_args, **_kwargs):
        raise AssertionError("不应命中 live http_other.service")

    live_service.send_http_other_summary = _unexpected_live_send_http_other_summary

    package_module = ModuleType("tg_bot.features.http_other")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.http_other"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.handlers = ModuleType("stale_handlers_alias")
    package_module.service = ModuleType("stale_service_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.service", live_service)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(
        package_module.send_http_other_summary(
            7,
            9,
            share_urls=["s1"],
            http_other_urls=["u1"],
            http_other_ctx={"u1": "ctx"},
            tmdb_id=11,
            season=2,
            hint_text="hint",
            wp_path_id=13,
        )
    ) == (
        "live-summary",
        (7, 9),
        {
            "share_urls": ["s1"],
            "http_other_urls": ["u1"],
            "http_other_ctx": {"u1": "ctx"},
            "tmdb_id": 11,
            "season": 2,
            "hint_text": "hint",
            "wp_path_id": 13,
        },
    )


def test_http_other_package_source_does_not_keep_handlers_helper_for_summary() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.http_other.handlers")' in source
    assert 'import_module("tg_bot.features.http_other.service")' not in source
    assert "return await _handlers_module().send_http_other_summary(" in source
