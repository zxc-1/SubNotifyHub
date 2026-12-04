from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from forward_bridge import mediahelp_subscription_gateway as gateway_module
from forward_bridge.models import ForwardSubscribePayload


@pytest.mark.asyncio
async def test_submit_create_request_returns_created_when_refresh_task_schedule_fails(monkeypatch) -> None:
    events: list[str] = []

    def _create_task_logged_raises(coro, *, name: str, log):  # type: ignore[no-untyped-def]
        events.append(f"schedule:{name}")
        coro.close()
        raise RuntimeError("task registry closed")

    response = (200, {"code": 0, "message": "created", "data": {"uuid": "created-uuid"}}, None, "created")
    monkeypatch.setattr(gateway_module, "mh_request_json", AsyncMock(return_value=response))
    monkeypatch.setattr(gateway_module, "create_task_logged", _create_task_logged_raises)

    state, detail, fields = await gateway_module.MediaHelpSubscriptionGateway()._submit_create_request(
        body={"tmdb_id": 1396},
        title="Breaking Bad",
        selected_seasons=[2],
    )

    assert (state, detail, fields) == ("created", "created", {"title": "Breaking Bad", "selected_seasons": [2], "uuid": "created-uuid"})
    assert events == []


@pytest.mark.asyncio
async def test_submit_create_request_returns_failed_when_200_body_is_not_json(monkeypatch) -> None:
    refresh_schedules: list[str] = []

    monkeypatch.setattr(gateway_module, "mh_request_json", AsyncMock(return_value=(200, {}, None, "<html>oops</html>")))
    monkeypatch.setattr(gateway_module, "_schedule_refresh_sub_cache_best_effort", lambda: refresh_schedules.append("refresh"))

    state, detail, fields = await gateway_module.MediaHelpSubscriptionGateway()._submit_create_request(
        body={"tmdb_id": 1396},
        title="Breaking Bad",
        selected_seasons=[2],
    )

    assert state == "failed"
    assert "MediaHelp 创建返回非 JSON" in fields["detail"]
    assert detail == "<html>oops</html>"
    assert refresh_schedules == []


@pytest.mark.asyncio
async def test_resolve_meta_discards_search_hit_when_primary_id_is_unparseable_and_tmdb_id_mismatches(monkeypatch) -> None:
    search_hit = {
        "id": "internal-1",
        "tmdb_id": 999,
        "title": "Wrong",
        "poster_path": "/wrong.jpg",
    }
    fetched_hit = {
        "id": 42,
        "title": "Right",
        "poster_path": "/right.jpg",
    }
    fetch = AsyncMock(return_value=fetched_hit)

    monkeypatch.setattr(gateway_module, "mh_search_media_by_name", AsyncMock(return_value=search_hit))
    monkeypatch.setattr(gateway_module, "fetch_tmdb_by_id", fetch)

    meta, media_type = await gateway_module.MediaHelpSubscriptionGateway()._resolve_meta(
        ForwardSubscribePayload(tmdbid="42", name="Demo", type="movie"),
        tmdb_id=42,
        media_type="movie",
    )

    assert media_type == "movie"
    assert meta == fetched_hit
    fetch.assert_awaited_once_with(42, "movie")


@pytest.mark.asyncio
async def test_build_meta_fields_treats_non_string_poster_path_as_missing(monkeypatch) -> None:
    fetch = AsyncMock(return_value={"poster_path": "/right.jpg"})
    monkeypatch.setattr(gateway_module, "fetch_tmdb_by_id", fetch)
    monkeypatch.setattr(gateway_module, "get_tmdb_image_url", lambda path: f"https://image.local{path}")

    result = await gateway_module.MediaHelpSubscriptionGateway()._build_meta_fields(
        ForwardSubscribePayload(tmdbid="42", name="Demo", type="movie"),
        tmdb_id=42,
        media_type="movie",
        meta={"title": "Demo", "poster_path": True},
    )

    assert result[4] == "https://image.local/right.jpg"
    fetch.assert_awaited_once_with(42, "movie")


def test_extract_defaults_does_not_stringify_container_values() -> None:
    defaults = {
        "cloud_type": ["115"],
        "account_identifier": {"id": "demo"},
        "save_dir": 123,
        "cron": ["bad"],
        "quality": ["4k"],
    }

    result = gateway_module.MediaHelpSubscriptionGateway()._extract_defaults(defaults)

    assert result == ("", "", "", "0 */6 * * *", "auto")


@pytest.mark.asyncio
async def test_build_meta_fields_ignores_poster_refetch_error_after_title_resolved(monkeypatch) -> None:
    fetch = AsyncMock(side_effect=RuntimeError("tmdb temporary unavailable"))
    monkeypatch.setattr(gateway_module, "fetch_tmdb_by_id", fetch)

    result = await gateway_module.MediaHelpSubscriptionGateway()._build_meta_fields(
        ForwardSubscribePayload(tmdbid="42", name="Demo", type="movie"),
        tmdb_id=42,
        media_type="movie",
        meta={"title": "Demo", "poster_path": ""},
    )

    assert result[0] == "Demo"
    assert result[4] == ""
    assert result[6] == "Demo"
    fetch.assert_awaited_once_with(42, "movie")
