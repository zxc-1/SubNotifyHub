from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

from forward_bridge import sub_cache
from forward_bridge.errors import MediaHelpSubscriptionListUnavailable


def test_is_season_subscribed_defaults_filter_off_when_settings_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    config_module = importlib.import_module("forward_bridge.config")

    def cur_settings_raises() -> object:
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr(config_module, "_cur_settings", cur_settings_raises)
    monkeypatch.setattr(config_module, "get_mediahelp_base", lambda: "")
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", config_module.get_enable_season_filter, raising=False)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"media_type": "tv", "uuid": "sub-tv", "selected_seasons": [1]}
    try:
        assert sub_cache.is_season_subscribed_from_cache(101, 2) is True
    finally:
        sub_cache.SUB_CACHE.clear()


def test_is_season_subscribed_respects_enabled_season_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    config_module = importlib.import_module("forward_bridge.config")
    monkeypatch.setattr(config_module, "_cur_settings", lambda: SimpleNamespace(ENABLE_SEASON_FILTER=True))
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", config_module.get_enable_season_filter, raising=False)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"media_type": "tv", "uuid": "sub-tv", "selected_seasons": [1]}
    try:
        assert sub_cache.is_season_subscribed_from_cache(101, 2) is False
    finally:
        sub_cache.SUB_CACHE.clear()


def test_sub_cache_ttl_defaults_when_settings_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    config_module = importlib.import_module("forward_bridge.config")

    def cur_settings_raises() -> object:
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr(config_module, "_cur_settings", cur_settings_raises)

    assert config_module.get_sub_cache_ttl() == 600


def test_sub_cache_min_interval_defaults_when_settings_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    config_module = importlib.import_module("forward_bridge.config")

    def cur_settings_raises() -> object:
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr(config_module, "_cur_settings", cur_settings_raises)

    assert config_module.get_sub_cache_min_interval_sec() == 2.0


@pytest.mark.asyncio
async def test_refresh_sub_cache_skips_non_dict_items_and_preserves_existing_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def list_with_malformed_item() -> list[object]:
        return [None]

    old_cache = dict(sub_cache.SUB_CACHE)
    old_time = sub_cache.SUB_CACHE_TIME
    old_last_attempt = sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", list_with_malformed_item)
    monkeypatch.setattr(sub_cache, "get_sub_cache_min_interval_sec", lambda: 0.0)
    monkeypatch.setattr(sub_cache, "get_sub_cache_ttl", lambda: 0)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"name": "existing"}
    sub_cache.SUB_CACHE_TIME = 0.0
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = -100.0
    try:
        await sub_cache._refresh_sub_cache_impl(force=False)
        assert sub_cache.SUB_CACHE == {101: {"name": "existing"}}
    finally:
        sub_cache.SUB_CACHE.clear()
        sub_cache.SUB_CACHE.update(old_cache)
        sub_cache.SUB_CACHE_TIME = old_time
        sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = old_last_attempt


@pytest.mark.asyncio
async def test_refresh_sub_cache_ignores_non_dict_nested_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def list_with_malformed_nested_fields() -> list[dict[str, object]]:
        return [{"params": ["bad"], "subscription_info": ["bad"], "tmdb_id": "202", "name": "From item"}]

    old_cache = dict(sub_cache.SUB_CACHE)
    old_time = sub_cache.SUB_CACHE_TIME
    old_last_attempt = sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", list_with_malformed_nested_fields)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE_TIME = 0.0
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = -100.0
    try:
        await sub_cache._refresh_sub_cache_impl(force=True)
        assert sub_cache.SUB_CACHE[("", 202)]["name"] == "From item"
    finally:
        sub_cache.SUB_CACHE.clear()
        sub_cache.SUB_CACHE.update(old_cache)
        sub_cache.SUB_CACHE_TIME = old_time
        sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = old_last_attempt


@pytest.mark.asyncio
async def test_refresh_sub_cache_preserves_existing_cache_when_list_response_is_not_iterable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def non_iterable_response() -> object:
        return None

    old_cache = dict(sub_cache.SUB_CACHE)
    old_time = sub_cache.SUB_CACHE_TIME
    old_last_attempt = sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT
    # 缓存要算当前 MediaHelp 实例的：别的用例留下的实例标记会让「没读全」按换了实例清空缓存
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", non_iterable_response)
    monkeypatch.setattr(sub_cache, "get_sub_cache_min_interval_sec", lambda: 0.0)
    monkeypatch.setattr(sub_cache, "get_sub_cache_ttl", lambda: 0)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[303] = {"name": "existing"}
    sub_cache.SUB_CACHE_TIME = 0.0
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = -100.0
    try:
        await sub_cache._refresh_sub_cache_impl(force=False)
        assert sub_cache.SUB_CACHE == {303: {"name": "existing"}}
    finally:
        sub_cache.SUB_CACHE.clear()
        sub_cache.SUB_CACHE.update(old_cache)
        sub_cache.SUB_CACHE_TIME = old_time
        sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = old_last_attempt


@pytest.mark.asyncio
async def test_refresh_sub_cache_force_preserves_existing_cache_when_list_response_is_not_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def non_list_response() -> object:
        return {"unexpected": "shape"}

    old_cache = dict(sub_cache.SUB_CACHE)
    old_time = sub_cache.SUB_CACHE_TIME
    old_last_attempt = sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT
    # 缓存要算当前 MediaHelp 实例的：别的用例留下的实例标记会让「没读全」按换了实例清空缓存
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", non_list_response)
    monkeypatch.setattr(sub_cache, "get_sub_cache_min_interval_sec", lambda: 0.0)
    monkeypatch.setattr(sub_cache, "get_sub_cache_ttl", lambda: 0)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[404] = {"name": "existing"}
    sub_cache.SUB_CACHE_TIME = 0.0
    sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = -100.0
    try:
        # 强制刷新的调用方要知道这次没刷新成（见 test_forward_bridge_sub_cache_incomplete_listing.py）
        with pytest.raises(MediaHelpSubscriptionListUnavailable):
            await sub_cache._refresh_sub_cache_impl(force=True)
        assert sub_cache.SUB_CACHE == {404: {"name": "existing"}}
    finally:
        sub_cache.SUB_CACHE.clear()
        sub_cache.SUB_CACHE.update(old_cache)
        sub_cache.SUB_CACHE_TIME = old_time
        sub_cache.SUB_CACHE_LAST_REFRESH_ATTEMPT = old_last_attempt


def test_is_season_subscribed_returns_false_for_unparseable_season(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"media_type": "tv", "uuid": "sub-tv", "selected_seasons": [1]}
    try:
        assert sub_cache.is_season_subscribed_from_cache(101, "not-a-season") is False  # type: ignore[arg-type]
    finally:
        sub_cache.SUB_CACHE.clear()


def test_is_season_subscribed_returns_false_for_unparseable_tmdb_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"media_type": "tv", "uuid": "sub-tv", "selected_seasons": [1]}
    try:
        assert sub_cache.is_season_subscribed_from_cache("bad-tmdb", 1) is False  # type: ignore[arg-type]
    finally:
        sub_cache.SUB_CACHE.clear()


def test_get_subscriptions_snapshot_does_not_share_nested_entries() -> None:
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"media_type": "tv", "uuid": "sub-tv", "name": "original", "raw": {"title": "raw-original"}}
    try:
        snapshot = sub_cache.get_subscriptions_snapshot()
        snapshot[101]["name"] = "mutated"
        snapshot[101]["raw"]["title"] = "raw-mutated"

        assert sub_cache.SUB_CACHE[101]["name"] == "original"
        assert sub_cache.SUB_CACHE[101]["raw"]["title"] == "raw-original"
    finally:
        sub_cache.SUB_CACHE.clear()


def test_get_sub_entry_does_not_share_cached_entry() -> None:
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE[101] = {"media_type": "tv", "uuid": "sub-tv", "name": "original", "raw": {"title": "raw-original"}}
    try:
        entry = sub_cache.get_sub_entry(101)
        assert entry is not None
        entry["name"] = "mutated"
        entry["raw"]["title"] = "raw-mutated"

        assert sub_cache.SUB_CACHE[101]["name"] == "original"
        assert sub_cache.SUB_CACHE[101]["raw"]["title"] == "raw-original"
    finally:
        sub_cache.SUB_CACHE.clear()
