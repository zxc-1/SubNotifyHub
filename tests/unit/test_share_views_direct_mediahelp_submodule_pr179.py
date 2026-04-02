from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/share/views.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale share.views helper::{name}")

    return _boom


def _load_share_views_with_stale_mediahelp_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    share_pkg = _make_package("tg_bot.features.share")
    mediahelp_pkg = _make_package("tg_bot.features.mediahelp")
    ports_pkg = _make_package("ports")

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api_module.tg_edit_message_kb = _noop_async

    live_mediahelp_views = ModuleType("tg_bot.features.mediahelp.views")
    live_mediahelp_views.kb_back_to_link = lambda: {"inline_keyboard": [[{"text": "live"}]]}

    stale_mediahelp_views = ModuleType("stale_mediahelp_views")
    stale_mediahelp_views.kb_back_to_link = _raise_stale("mediahelp.views.kb_back_to_link")

    module = ModuleType("tg_bot.features.share.views")
    module.__file__ = str(VIEWS_PATH)
    module.__package__ = "tg_bot.features.share"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.features.mediahelp": mediahelp_pkg,
        "tg_bot.features.mediahelp.views": live_mediahelp_views,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.features.share.views": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    mediahelp_pkg.views = stale_mediahelp_views

    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), module.__dict__)
    return module


def test_share_views_use_direct_live_mediahelp_views_submodule(monkeypatch) -> None:
    module = _load_share_views_with_stale_mediahelp_alias(monkeypatch)
    edits: list[tuple[int, int, str, object]] = []
    expected_text = (
        "🔗 **绑定分享与 TMDB**\n\n"
        "把 115 分享和 TMDB 关联起来，之后同一个分享码再次提交时会直接走绑定。\n\n"
        "用法示例：\n"
        "- 先发分享链接：`https://115.com/s/xxxx`\\n"
        "- 再发 TMDB：`https://www.themoviedb.org/movie/123` 或 `tmdb:123`\\n\n"
        "也可以直接一条消息：`分享链接 + 空格 + TMDB 链接`"
    )

    async def _fake_edit(chat_id: int, message_id: int, text: str, reply_markup=None):  # type: ignore[no-untyped-def]
        edits.append((chat_id, message_id, text, reply_markup))

    monkeypatch.setattr(module, "tg_edit_message_kb", _fake_edit)

    asyncio.run(module.render_link_help_view(1, 2, 3, "bind_help"))

    assert edits == [
        (
            1,
            3,
            expected_text,
            {"inline_keyboard": [[{"text": "live"}]]},
        )
    ]


def test_share_views_source_uses_direct_mediahelp_submodule_import() -> None:
    source = VIEWS_PATH.read_text(encoding="utf-8")

    assert "from ..mediahelp import views" not in source
    assert 'import_module("tg_bot.features.mediahelp.views")' in source
