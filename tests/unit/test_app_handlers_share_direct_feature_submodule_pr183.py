from __future__ import annotations

import asyncio
import sys
from types import ModuleType, SimpleNamespace

from tests.unit.test_app_feature_handlers_live_modules_pr102 import (
    SHARE_PATH,
    _load_handlers_share_with_fake_feature,
)


def test_handlers_share_handle_share_without_tmdb_prefers_direct_feature_submodule(monkeypatch) -> None:
    handlers_share = _load_handlers_share_with_fake_feature(monkeypatch)
    live_calls: list[tuple[str, tuple, dict]] = []
    stale_calls: list[tuple[tuple, dict]] = []

    stale_share = ModuleType("stale_share")

    async def _stale(*args, **kwargs):
        stale_calls.append((args, kwargs))
        return SimpleNamespace(text="stale", reply_markup=None)

    stale_share.handle_share_without_tmdb = _stale
    stale_share.handle_share_link = _stale
    sys.modules["tg_bot.features"].share = stale_share

    share_v2 = ModuleType("tg_bot.features.share")

    async def _live_without(*args, **kwargs):
        live_calls.append(("without_tmdb", args, kwargs))

    async def _live_link(*args, **kwargs):
        live_calls.append(("with_tmdb", args, kwargs))
        return SimpleNamespace(text="live", reply_markup=None)

    share_v2.handle_share_without_tmdb = _live_without
    share_v2.handle_share_link = _live_link
    monkeypatch.setitem(sys.modules, "tg_bot.features.share", share_v2)

    asyncio.run(
        handlers_share.handle_share(
            chat_id=1,
            user_id=2,
            chat_type="private",
            parsed={
                "share_url": "https://115.com/s/abc?password=def",
                "hint_text": "hint",
                "season": "3",
            },
        )
    )

    assert live_calls == [
        (
            "without_tmdb",
            (),
            {
                "chat_id": 1,
                "user_id": 2,
                "share_url": "https://115.com/s/abc?password=def",
                "hint_text": "hint",
                "season_hint": 3,
            },
        )
    ]
    assert stale_calls == []


def test_handlers_share_handle_share_with_tmdb_prefers_direct_feature_submodule(monkeypatch) -> None:
    handlers_share = _load_handlers_share_with_fake_feature(monkeypatch)
    live_calls: list[tuple[str, tuple, dict]] = []
    stale_calls: list[tuple[tuple, dict]] = []

    stale_share = ModuleType("stale_share")

    async def _stale(*args, **kwargs):
        stale_calls.append((args, kwargs))
        return SimpleNamespace(text="stale", reply_markup=None)

    stale_share.handle_share_without_tmdb = _stale
    stale_share.handle_share_link = _stale
    sys.modules["tg_bot.features"].share = stale_share

    share_v2 = ModuleType("tg_bot.features.share")

    async def _live_without(*args, **kwargs):
        live_calls.append(("without_tmdb", args, kwargs))

    async def _live_link(*args, **kwargs):
        live_calls.append(("with_tmdb", args, kwargs))
        return SimpleNamespace(text="live", reply_markup=None)

    share_v2.handle_share_without_tmdb = _live_without
    share_v2.handle_share_link = _live_link
    monkeypatch.setitem(sys.modules, "tg_bot.features.share", share_v2)

    asyncio.run(
        handlers_share.handle_share(
            chat_id=9,
            user_id=10,
            chat_type="private",
            parsed={
                "share_url": "https://115.com/s/tmdb?password=xyz",
                "tmdb_id": "12345",
                "season": "2",
            },
        )
    )

    assert live_calls == [
        (
            "with_tmdb",
            (9, 12345, "https://115.com/s/tmdb?password=xyz"),
            {
                "user_id": 10,
                "season": 2,
                "media_type": "tv",
            },
        )
    ]
    assert stale_calls == []


def test_handlers_share_source_does_not_keep_sh_alias_calls() -> None:
    source = SHARE_PATH.read_text(encoding="utf-8")

    assert "sh.handle_share_link" not in source
    assert "sh.handle_share_without_tmdb" not in source
