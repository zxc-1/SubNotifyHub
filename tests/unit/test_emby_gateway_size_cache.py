from __future__ import annotations

from typing import Any

import pytest

from services.dedup.emby_gateway import EmbyGateway


@pytest.mark.asyncio
async def test_total_size_fast_does_not_double_count_on_second_call() -> None:
    class _Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "Items": [
                    {"Size": 10},
                    {"Size": 20},
                ],
            }

    class _Http:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            return _Response()

    gateway = EmbyGateway("https://emby.example", "key")

    first, first_warning = await gateway._get_total_size_fast(_Http())
    second, second_warning = await gateway._get_total_size_fast(_Http())

    assert first_warning is None
    assert second_warning is None
    assert first == 30
    assert second == 30


@pytest.mark.asyncio
async def test_total_size_fast_reuses_recent_cached_total_without_rescanning() -> None:
    class _Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "Items": [
                    {"Size": 10},
                    {"Size": 20},
                ],
            }

    class _Http:
        def __init__(self) -> None:
            self.calls = 0

        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            self.calls += 1
            return _Response()

    gateway = EmbyGateway("https://emby.example", "key")
    http = _Http()

    first, first_warning = await gateway._get_total_size_fast(http)
    second, second_warning = await gateway._get_total_size_fast(http)

    assert first_warning is None
    assert second_warning is None
    assert first == 30
    assert second == 30
    assert http.calls == 1


@pytest.mark.asyncio
async def test_emby_gateway_refreshes_cached_shared_http_client_when_closed(monkeypatch) -> None:
    import core.http as core_http

    class _Http:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = False

    first = _Http("first")
    second = _Http("second")
    clients = [first, second]

    async def _get_http_client() -> _Http:
        return clients.pop(0)

    monkeypatch.setattr(core_http, "get_http_client", _get_http_client, raising=False)

    gateway = EmbyGateway("https://emby.example", "key")

    cached = await gateway._get_http_client()
    first.closed = True
    refreshed = await gateway._get_http_client()

    assert cached is first
    assert refreshed is second
    assert refreshed.closed is False


@pytest.mark.asyncio
async def test_total_size_fast_rejects_non_object_json_without_partial_warning() -> None:
    class _Response:
        status_code = 200

        def json(self) -> list[str]:
            return ["not", "object"]

    class _Http:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            return _Response()

    gateway = EmbyGateway("https://emby.example", "key")

    total, warning = await gateway._get_total_size_fast(_Http())

    assert total == 0
    assert warning is None


@pytest.mark.asyncio
async def test_total_size_rejects_non_object_json_without_fail_log(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Response:
        status_code = 200

        def json(self) -> list[str]:
            return ["not", "object"]

    class _Http:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            return _Response()

    fail_calls: list[dict[str, Any]] = []

    def _fail(*_args: Any, **kwargs: Any) -> None:
        fail_calls.append(kwargs)

    import services.dedup.emby_gateway as emby_gateway_module

    monkeypatch.setattr(emby_gateway_module.logger, "fail", _fail)
    gateway = EmbyGateway("https://emby.example", "key")

    total = await gateway._get_total_size(_Http())  # noqa: SLF001

    assert total == 0
    assert fail_calls == []


@pytest.mark.asyncio
async def test_total_size_skips_non_object_items_without_dropping_valid_sizes(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "Items": [
                    {"MediaSources": [{"Size": 10}]},
                    "not-object",
                    {"MediaSources": [{"Size": 20}]},
                ],
            }

    class _Http:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            return _Response()

    fail_calls: list[dict[str, Any]] = []

    def _fail(*_args: Any, **kwargs: Any) -> None:
        fail_calls.append(kwargs)

    import services.dedup.emby_gateway as emby_gateway_module

    monkeypatch.setattr(emby_gateway_module.logger, "fail", _fail)
    gateway = EmbyGateway("https://emby.example", "key")

    total = await gateway._get_total_size(_Http())  # noqa: SLF001

    assert total == 30
    assert fail_calls == []


@pytest.mark.asyncio
async def test_total_size_counts_single_object_media_sources() -> None:
    class _Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "Items": [
                    {"MediaSources": {"Size": 42}},
                ],
            }

    class _Http:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            return _Response()

    gateway = EmbyGateway("https://emby.example", "key")

    total = await gateway._get_total_size(_Http())  # noqa: SLF001

    assert total == 42


@pytest.mark.asyncio
async def test_total_size_defaults_malformed_total_record_count_without_dropping_total() -> None:
    class _Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "Items": [
                    {"MediaSources": [{"Size": 11}]},
                ],
                "TotalRecordCount": "not-a-number",
            }

    class _Http:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            return _Response()

    gateway = EmbyGateway("https://emby.example", "key")

    total = await gateway._get_total_size(_Http())  # noqa: SLF001

    assert total == 11
