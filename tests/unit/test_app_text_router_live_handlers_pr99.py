from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/text_router.py"


def _make_async_recorder(tag: str, calls: list[tuple[str, tuple, dict]]):
    async def _recorder(*args, **kwargs):
        calls.append((tag, args, kwargs))
        return tag

    return _recorder


def _load_text_router_with_fake_handlers(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]

    text_router = ModuleType("tg_bot.app.text_router")
    text_router.__file__ = str(MODULE_PATH)
    text_router.__package__ = "tg_bot.app"

    text_handlers = ModuleType("tg_bot.app.text_handlers")
    for name in [
        "handle_cloud115_offline",
        "handle_cloud115_qrcode_login",
        "handle_plain_text",
        "handle_share",
        "handle_share_need_tmdb",
        "handle_url_sets",
    ]:
        setattr(text_handlers, name, _make_async_recorder(f"init:{name}", []))

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.app", app_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.app.text_router", text_router)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.app.text_handlers", text_handlers)

    source = MODULE_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(MODULE_PATH), "exec"), text_router.__dict__)
    return text_router, text_handlers


def test_text_router_dispatch_uses_live_text_handlers_module(monkeypatch) -> None:
    text_router, text_handlers = _load_text_router_with_fake_handlers(monkeypatch)

    calls: list[tuple[str, tuple, dict]] = []
    text_handlers.handle_share_need_tmdb = _make_async_recorder("share_need_tmdb", calls)
    text_handlers.handle_url_sets = _make_async_recorder("url_sets", calls)
    text_handlers.handle_share = _make_async_recorder("share", calls)
    text_handlers.handle_cloud115_offline = _make_async_recorder("cloud115_offline", calls)
    text_handlers.handle_cloud115_qrcode_login = _make_async_recorder("cloud115_qrcode_login", calls)
    text_handlers.handle_plain_text = _make_async_recorder("text", calls)

    assert asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "share_need_tmdb"}))
    assert asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "url_sets"}))
    assert asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "share"}))
    assert asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "cloud115_offline"}))
    assert asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "cloud115_qrcode_login"}))
    assert asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "text", "text": "hello"}))

    assert [tag for tag, _args, _kwargs in calls] == [
        "share_need_tmdb",
        "url_sets",
        "share",
        "cloud115_offline",
        "cloud115_qrcode_login",
        "text",
    ]


def test_text_router_source_does_not_freeze_text_handlers_exports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .text_handlers import (" not in source
