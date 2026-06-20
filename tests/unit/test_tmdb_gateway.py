from __future__ import annotations

from typing import Any, Mapping

import pytest

from integrations.tmdb_gateway import DefaultTmdbGateway
from ports.http_client import HttpResponse


class _Http:
    def __init__(self, resp: HttpResponse) -> None:
        self.resp = resp

    async def get(self, url: str, *, params: Mapping[str, Any] | None = None, timeout: float | None = None) -> HttpResponse:
        return self.resp


class _Settings:
    TMDB_API_KEY = "k"
    TMDB_LANGUAGE = "en-US"
    TMDB_REGION = "US"


class _BuildUrl:
    def __call__(self, path: str) -> str:
        return f"https://example.test{path}"


@pytest.mark.asyncio
async def test_get_json_returns_none_when_200_response_body_is_not_json() -> None:
    resp = HttpResponse(status_code=200, headers={}, content=b"<html>oops</html>")
    gw = DefaultTmdbGateway(http=_Http(resp), settings=_Settings(), build_api_url=_BuildUrl(), timeout_s=1.0)

    got = await gw.get_json("/search/movie", params={"query": "x"})

    assert got is None
