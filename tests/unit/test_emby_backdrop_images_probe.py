from __future__ import annotations

import os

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
