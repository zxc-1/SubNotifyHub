from __future__ import annotations

from typing import Any, Mapping

import pytest

from integrations.tmdb_gateway import DefaultTmdbGateway
from ports.http_client import HttpResponse


class _CapturingHttp:
    def __init__(self) -> None:
        self.params: Mapping[str, Any] | None = None

    async def get(self, url: str, *, params: Mapping[str, Any] | None = None, timeout: float | None = None) -> HttpResponse:
        self.params = params
        return HttpResponse(status_code=200, headers={}, content=b'{"ok": true}')


class _Settings:
    TMDB_API_KEY = "k"
    TMDB_LANGUAGE = "en-US"
    TMDB_REGION = "US"


@pytest.mark.asyncio
async def test_search_treats_false_string_include_adult_as_false() -> None:
    http = _CapturingHttp()
    gw = DefaultTmdbGateway(http=http, settings=_Settings(), build_api_url=lambda path: f"https://example.test{path}", timeout_s=1.0)

    await gw.search("movie", query="demo", include_adult="false")  # type: ignore[arg-type]

    assert http.params is not None
    assert http.params["include_adult"] is False
