from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from settings.runtime import reload_settings, set_settings


@pytest.fixture(autouse=True)
def _reset_settings_cache() -> None:
    set_settings(None)
    yield
    set_settings(None)
    for k in [
        "EMBY_COVER_PROBE_IMAGES_ENABLED",
        "COVERS_FAST_PROBE_ENABLED",
        "COVERS_FAST_PROBE_BUDGET_MS",
        "EMBY_WAIT_FOR_IMAGE_ENABLED",
        "EMBY_WAIT_FOR_IMAGE_MAX_WAIT",
        "EMBY_BASE_URL",
        "EMBY_API_KEY",
    ]:
        os.environ.pop(k, None)


def test_pick_best_backdrop_from_images_payload_list() -> None:
    from notifier.service.emby import _pick_best_backdrop_from_images_payload

    payload = [
        {"ImageType": "Primary", "Tag": "p"},
        {"ImageType": "Backdrop", "ImageIndex": 1, "Tag": "b1"},
        {"ImageType": "Backdrop", "ImageIndex": 0, "Tag": "b0"},
    ]

    picked = _pick_best_backdrop_from_images_payload(payload)
    assert picked == (0, "b0")


def test_pick_best_backdrop_from_images_payload_dict() -> None:
    from notifier.service.emby import _pick_best_backdrop_from_images_payload

    payload = {
        "Images": [
            {"ImageType": "Backdrop", "ImageIndex": 2, "Tag": "b2"},
            {"ImageType": "Backdrop", "ImageIndex": 0, "Tag": "b0"},
        ]
    }

    picked = _pick_best_backdrop_from_images_payload(payload)
    assert picked == (0, "b0")


@pytest.mark.asyncio
async def test_covers_fast_probe_uses_emby_images(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ["COVERS_FAST_PROBE_ENABLED"] = "1"
    os.environ["COVERS_FAST_PROBE_BUDGET_MS"] = "200"
    os.environ["EMBY_COVER_PROBE_IMAGES_ENABLED"] = "1"
    os.environ["EMBY_WAIT_FOR_IMAGE_ENABLED"] = "1"
    os.environ["EMBY_WAIT_FOR_IMAGE_MAX_WAIT"] = "15"
    os.environ["EMBY_BASE_URL"] = "http://emby.local"
    os.environ["EMBY_API_KEY"] = "k"
    reload_settings()

    from domain.models import EmbyItem, LocalMeta
    from notifier.service import enrich_covers as m
    from notifier.service.enrich import _ensure_covers_with_optional_refetch

    async def _fake_probe(item_id: str, *, stats=None):
        return ("http://emby.local/Items/S1/Images/Backdrop/0?tag=abc&api_key=k", None)

    async def _boom_refetch(*args, **kwargs):
        raise AssertionError("_refetch_item_from_emby should not be called when fast probe succeeds")

    monkeypatch.setattr(m, "_probe_emby_backdrop_url_from_images", _fake_probe)
    monkeypatch.setattr(m, "_refetch_item_from_emby", _boom_refetch)

    item = EmbyItem(Id="I1", Name="X", Type="Episode")
    item_raw = {"Id": "I1", "SeriesId": "S1"}
    local = LocalMeta(title="X", media_type="episode", series_id="S1")

    poster_path, poster_url, fanart_path, fanart_url, local_final = await _ensure_covers_with_optional_refetch(
        item_id="I1",
        item_raw=item_raw,
        item=item,
        local_meta=local,
        tmdb_meta=None,
        nfo_meta=None,
        is_adult=False,
        library_name=None,
    )

    assert fanart_path is None
    assert fanart_url is not None
    assert "Backdrop/0" in fanart_url
    assert local_final.emby_backdrop_url is not None


@pytest.mark.asyncio
async def test_covers_fast_probe_parses_string_false_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.models import EmbyItem, LocalMeta
    from notifier.service import enrich_covers_probe_ops as probe_ops

    async def _boom(*args, **kwargs):
        raise AssertionError("fast probe should stay disabled")

    monkeypatch.setattr(probe_ops, "try_emby_fast_probe", _boom)
    monkeypatch.setattr(probe_ops, "try_tmdb_fast_probe", _boom)

    item = EmbyItem(Id="I1", Name="X", Type="Episode")
    local = LocalMeta(title="X", media_type="episode")

    result, tmdb_meta = await probe_ops.run_fast_probe_if_enabled(
        settings=SimpleNamespace(COVERS_FAST_PROBE_ENABLED="false", COVERS_FAST_PROBE_BUDGET_MS=200),
        item_id="I1",
        item_raw={"Id": "I1"},
        item=item,
        local_meta=local,
        tmdb_meta=None,
        nfo_meta=None,
        is_adult=False,
        fanart_path=None,
        fanart_url=None,
    )

    assert result is None
    assert tmdb_meta is None


@pytest.mark.asyncio
async def test_covers_fast_probe_defaults_corrupt_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.models import EmbyItem, LocalMeta
    from notifier.service import enrich_covers_probe_ops as probe_ops

    async def _boom(*args, **kwargs):
        raise AssertionError("corrupt budget should disable fast probe")

    monkeypatch.setattr(probe_ops, "try_emby_fast_probe", _boom)
    monkeypatch.setattr(probe_ops, "try_tmdb_fast_probe", _boom)

    item = EmbyItem(Id="I1", Name="X", Type="Episode")
    local = LocalMeta(title="X", media_type="episode")

    result, tmdb_meta = await probe_ops.run_fast_probe_if_enabled(
        settings=SimpleNamespace(COVERS_FAST_PROBE_ENABLED=True, COVERS_FAST_PROBE_BUDGET_MS="oops"),
        item_id="I1",
        item_raw={"Id": "I1"},
        item=item,
        local_meta=local,
        tmdb_meta=None,
        nfo_meta=None,
        is_adult=False,
        fanart_path=None,
        fanart_url=None,
    )

    assert result is None
    assert tmdb_meta is None


@pytest.mark.asyncio
async def test_covers_fast_probe_parses_string_false_emby_images(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.models import EmbyItem, LocalMeta
    from notifier.service import enrich_covers_probe_ops as probe_ops

    calls: list[str] = []

    async def _boom_emby(*args, **kwargs):
        raise AssertionError("emby image probe should stay disabled")

    async def _fake_tmdb(*args, **kwargs):
        calls.append("tmdb")
        return None

    monkeypatch.setattr(probe_ops, "try_emby_fast_probe", _boom_emby)
    monkeypatch.setattr(probe_ops, "try_tmdb_fast_probe", _fake_tmdb)

    item = EmbyItem(Id="I1", Name="X", Type="Episode")
    local = LocalMeta(title="X", media_type="episode")

    result, tmdb_meta = await probe_ops.run_fast_probe_if_enabled(
        settings=SimpleNamespace(
            COVERS_FAST_PROBE_ENABLED=True,
            COVERS_FAST_PROBE_BUDGET_MS=200,
            EMBY_COVER_PROBE_IMAGES_ENABLED="false",
        ),
        item_id="I1",
        item_raw={"Id": "I1"},
        item=item,
        local_meta=local,
        tmdb_meta=None,
        nfo_meta=None,
        is_adult=False,
        fanart_path=None,
        fanart_url=None,
    )

    assert result is None
    assert tmdb_meta is None
    assert calls == ["tmdb"]


@pytest.mark.asyncio
async def test_wait_for_emby_fanart_stops_when_refetch_cannot_be_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    # 回查拿到的条目解析不了是确定性的失败：以前会不等待直接进入下一轮，在 max_wait 之内连续请求 Emby。
    from domain.models import LocalMeta
    from notifier.service import enrich_covers as cover_core
    from notifier.service import enrich_covers_probe_ops as probe_ops

    calls: list[str] = []

    async def _fake_refetch(item_id: str, *, stats=None):
        calls.append(item_id)
        return {"Id": item_id, "Name": None, "Type": 123}, None

    def _unparseable(**kwargs):
        return None

    monkeypatch.setattr(cover_core, "_refetch_item_from_emby", _fake_refetch)
    monkeypatch.setattr(probe_ops, "build_fresh_local_meta", _unparseable)

    result = await probe_ops.wait_for_emby_fanart(
        item_id="42",
        local_meta=LocalMeta(title="T"),
        item_raw={},
        tmdb_meta=None,
        nfo_meta=None,
        is_adult=False,
        library_name=None,
        poster_path="/p.jpg",
        poster_url=None,
        fanart_path=None,
        fanart_url=None,
        max_wait=2,
        interval=1,
    )

    assert calls == ["42"]
    assert result[0] == "/p.jpg"
    assert result[2] is None and result[3] is None
