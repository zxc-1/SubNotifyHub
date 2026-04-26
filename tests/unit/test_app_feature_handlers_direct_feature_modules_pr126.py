from __future__ import annotations

import asyncio
import sys
from types import ModuleType

from tests.unit.test_app_feature_handlers_live_modules_pr102 import (
    CLOUD115_PATH,
    MISC_PATH,
    SHARE_PATH,
    _load_handlers_cloud115_with_fake_feature,
    _load_handlers_misc_with_fake_feature,
    _load_handlers_share_with_fake_feature,
)


def test_handlers_share_prefers_direct_feature_submodule_over_stale_package_alias(monkeypatch) -> None:
    handlers_share = _load_handlers_share_with_fake_feature(monkeypatch)
    live_calls: list[tuple[tuple, dict]] = []
    stale_calls: list[tuple[tuple, dict]] = []

    stale_share = ModuleType("stale_share")

    async def _stale(*args, **kwargs):
        stale_calls.append((args, kwargs))

    stale_share.handle_share_without_tmdb = _stale
    stale_share.handle_share_link = _stale
    sys.modules["tg_bot.features"].share = stale_share

    share_v2 = ModuleType("tg_bot.features.share")

    async def _live(*args, **kwargs):
        live_calls.append((args, kwargs))

    share_v2.handle_share_without_tmdb = _live
    share_v2.handle_share_link = _live
    monkeypatch.setitem(sys.modules, "tg_bot.features.share", share_v2)

    asyncio.run(
        handlers_share.run_share_urls(
            chat_id=1,
            user_id=2,
            share_urls=["https://115.com/s/abc?password=def"],
            tmdb_id=None,
            season=None,
            hint_text="hint",
            hint_text_raw="hint raw",
        )
    )

    assert live_calls == [
        (
            (),
            {
                "chat_id": 1,
                "user_id": 2,
                "share_url": "https://115.com/s/abc?password=def",
                "hint_text": "hint",
                "hint_text_raw": "hint raw",
                "season_hint": None,
                "edit_message_id": None,
                "share_submit_gateway": None,
            },
        )
    ]
    assert stale_calls == []


def test_handlers_cloud115_prefers_direct_feature_submodule_over_stale_package_alias(monkeypatch) -> None:
    handlers_cloud115 = _load_handlers_cloud115_with_fake_feature(monkeypatch)
    live_calls: list[tuple[tuple, dict]] = []
    stale_calls: list[tuple[tuple, dict]] = []

    stale_cloud115 = ModuleType("stale_cloud115")

    async def _stale(*args, **kwargs):
        stale_calls.append((args, kwargs))

    stale_cloud115.handle_cloud115_qrcode_login = _stale
    stale_cloud115.handle_cloud115_offline = _stale
    stale_cloud115.start_offdir_picker = _stale
    sys.modules["tg_bot.features"].cloud115 = stale_cloud115

    cloud115_v2 = ModuleType("tg_bot.features.cloud115")

    async def _live(*args, **kwargs):
        live_calls.append((args, kwargs))

    cloud115_v2.handle_cloud115_qrcode_login = _live
    cloud115_v2.handle_cloud115_offline = _live
    cloud115_v2.start_offdir_picker = _live
    monkeypatch.setitem(sys.modules, "tg_bot.features.cloud115", cloud115_v2)

    asyncio.run(handlers_cloud115.handle_cloud115_qrcode_login(chat_id=7, user_id=8))

    assert live_calls == [((7, 8), {})]
    assert stale_calls == []


def test_handlers_misc_prefers_direct_feature_submodule_over_stale_package_alias(monkeypatch) -> None:
    handlers_misc = _load_handlers_misc_with_fake_feature(monkeypatch)
    live_calls: list[tuple[tuple, dict]] = []
    stale_calls: list[tuple[tuple, dict]] = []

    stale_http_other = ModuleType("stale_http_other")

    async def _stale(*args, **kwargs):
        stale_calls.append((args, kwargs))

    stale_http_other.send_http_other_summary = _stale
    sys.modules["tg_bot.features"].http_other = stale_http_other

    http_other_v2 = ModuleType("tg_bot.features.http_other")

    async def _live(*args, **kwargs):
        live_calls.append((args, kwargs))

    http_other_v2.send_http_other_summary = _live
    monkeypatch.setitem(sys.modules, "tg_bot.features.http_other", http_other_v2)

    asyncio.run(
        handlers_misc.handle_http_other_summary(
            chat_id=9,
            user_id=10,
            share_urls=["s1"],
            http_other_urls=["u1"],
            http_other_ctx={"u1": {}},
            tmdb_id=11,
            season=1,
            hint_text="h",
            wp_path_id=12,
        )
    )

    assert live_calls == [
        (
            (),
            {
                "chat_id": 9,
                "user_id": 10,
                "share_urls": ["s1"],
                "http_other_urls": ["u1"],
                "http_other_ctx": {"u1": {}},
                "tmdb_id": 11,
                "season": 1,
                "hint_text": "h",
                "wp_path_id": 12,
            },
        )
    ]
    assert stale_calls == []


def test_feature_handlers_sources_do_not_keep_package_root_feature_imports() -> None:
    share_source = SHARE_PATH.read_text(encoding="utf-8")
    cloud115_source = CLOUD115_PATH.read_text(encoding="utf-8")
    misc_source = MISC_PATH.read_text(encoding="utf-8")

    assert "from ..features import share" not in share_source
    assert "from ..features import cloud115" not in cloud115_source
    assert "from ..features import http_other" not in misc_source
