from __future__ import annotations

import pytest

from services.dedup.emby_gateway import EmbyGateway


class _FakeHttp:
    pass


@pytest.mark.asyncio
async def test_get_library_stats_counts_adult_library_names() -> None:
    gateway = EmbyGateway("http://emby.local", "api-key")

    async def _fake_get_http_client():
        return _FakeHttp()

    async def _fake_get_item_counts(_http):
        return {"MovieCount": 2, "SeriesCount": 3}

    async def _fake_get_libraries(_http):
        return [
            {"Name": "Adult Vault", "CollectionType": "adult"},
            {"Name": "Movies", "CollectionType": "movies"},
        ]

    async def _fake_get_total_size_fast(_http, max_seconds: float = 5.0):
        return 123, None

    gateway._get_http_client = _fake_get_http_client  # type: ignore[method-assign]
    gateway._get_item_counts = _fake_get_item_counts  # type: ignore[method-assign]
    gateway._get_libraries = _fake_get_libraries  # type: ignore[method-assign]
    gateway._get_total_size_fast = _fake_get_total_size_fast  # type: ignore[method-assign]

    stats = await gateway.get_library_stats()

    assert stats == {
        "movie_count": 2,
        "series_count": 3,
        "adult_count": 1,
        "total_size": 123,
    }
