from __future__ import annotations

import pytest

from web_access.asset_service import AssetService, _host_matches
from web_access.models import AssetRequest


class _FakeResponse:
    def __init__(
        self,
        *,
        ok: bool = True,
        status: int = 200,
        body: bytes = b"asset-bytes",
        url: str = "https://img.example.com/cover.jpg",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.ok = ok
        self.status = status
        self._body = body
        self.url = url
        self.headers = headers or {"content-type": "image/jpeg"}
        self.disposed = False

    async def body(self) -> bytes:
        return self._body

    async def dispose(self) -> None:
        self.disposed = True


class _FakeContextRequest:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    async def get(self, url: str, *, timeout: int, headers: dict[str, str] | None = None):
        self.calls.append({"url": url, "timeout": timeout, "headers": dict(headers or {})})
        return self.response


class _FakeHttpFetcher:
    def __init__(
        self,
        payload: bytes = b"http-bytes",
        *,
        status: int | None = 200,
        final_url: str = "https://img.example.com/gallery-1.jpg",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.payload = payload
        self.status = status
        self.final_url = final_url
        self.headers = headers or {"content-type": "image/jpeg"}
        self.calls: list[dict[str, object]] = []

    async def get_bytes(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        response = await self.get_bytes_response(url, headers=headers, cookies=cookies, timeout=timeout)
        return response.body

    async def get_bytes_response(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "cookies": dict(cookies or {}),
                "timeout": timeout,
            }
        )
        return type(
            "_FakeBytesResponse",
            (),
            {
                "status": self.status,
                "final_url": self.final_url or url,
                "headers": self.headers,
                "body": self.payload,
            },
        )()


class _FakeGateway:
    def __init__(self, *, bundle: dict[str, object] | None = None, session_client: dict[str, object] | None = None) -> None:
        self.bundle = bundle
        self.session_client = session_client
        self.bundle_calls: list[dict[str, object]] = []
        self.session_calls: list[dict[str, object]] = []

    def export_state_bundle(self, session_key: str, backend_name: str | None = None) -> dict[str, object] | None:
        self.bundle_calls.append({"session_key": session_key, "backend_name": backend_name})
        return self.bundle

    def get_session_client(self, session_key: str, backend_name: str | None = None):  # type: ignore[no-untyped-def]
        self.session_calls.append({"session_key": session_key, "backend_name": backend_name})
        return self.session_client


def test_asset_cookie_domain_only_matches_same_host_or_subdomain() -> None:
    assert _host_matches(".example.com", "example.com") is True
    assert _host_matches(".example.com", "img.example.com") is True
    assert _host_matches("img.example.com", "example.com") is False


@pytest.mark.asyncio
async def test_asset_service_prefers_stealth_context_request_when_session_client_exists() -> None:
    response = _FakeResponse()
    context_request = _FakeContextRequest(response)
    gateway = _FakeGateway(
        bundle={
            "mode": "stealth",
            "backend_name": "cloakbrowser",
            "cookies": [{"name": "cf_clearance", "value": "token", "domain": ".img.example.com"}],
            "user_agent": "UA/1.0",
        },
        session_client={"context": type("_Ctx", (), {"request": context_request})()},
    )
    service = AssetService(page_gateway=gateway)

    snapshot = await service.fetch(
        AssetRequest(
            source="sehuatang",
            url="https://img.example.com/cover.jpg",
            purpose="cover",
            referer="https://sehuatang.org/thread-1001-1-1.html",
            session_key="sehuatang:sehuatang.org",
            prefer_session=True,
        )
    )

    assert snapshot.ok is True
    assert snapshot.mode == "stealth"
    assert snapshot.body == b"asset-bytes"
    assert context_request.calls[0]["headers"]["Referer"] == "https://sehuatang.org/thread-1001-1-1.html"
    assert response.disposed is True


@pytest.mark.asyncio
async def test_asset_service_falls_back_to_http_fetcher_with_cookies_when_no_context_request() -> None:
    http_fetcher = _FakeHttpFetcher()
    gateway = _FakeGateway(
        bundle={
            "mode": "stealth",
            "backend_name": "undetected_chromedriver",
            "cookies": [
                {"name": "cf_clearance", "value": "token", "domain": ".img.example.com"},
                {"name": "sid", "value": "cookie-2", "domain": ".img.example.com"},
            ],
            "user_agent": "UA/2.0",
        },
        session_client={"driver": object()},
    )
    service = AssetService(page_gateway=gateway, http_fetcher_factory=lambda **_: http_fetcher)

    snapshot = await service.fetch(
        AssetRequest(
            source="sehuatang",
            url="https://img.example.com/gallery-1.jpg",
            purpose="gallery",
            referer="https://sehuatang.org/thread-1001-1-1.html",
            session_key="sehuatang:sehuatang.org",
            prefer_session=True,
        )
    )

    assert snapshot.ok is True
    assert snapshot.mode == "http"
    assert snapshot.status == 200
    assert snapshot.content_type == "image/jpeg"
    assert snapshot.body == b"http-bytes"
    assert http_fetcher.calls[0]["headers"]["Referer"] == "https://sehuatang.org/thread-1001-1-1.html"
    assert http_fetcher.calls[0]["cookies"] == {"cf_clearance": "token", "sid": "cookie-2"}


@pytest.mark.asyncio
async def test_asset_service_http_fallback_preserves_non_2xx_status() -> None:
    http_fetcher = _FakeHttpFetcher(
        payload=b"login page",
        status=403,
        final_url="https://img.example.com/login",
        headers={"content-type": "text/html"},
    )
    gateway = _FakeGateway(
        bundle={
            "mode": "stealth",
            "backend_name": "undetected_chromedriver",
            "cookies": [{"name": "cf_clearance", "value": "token", "domain": ".img.example.com"}],
        },
        session_client={"driver": object()},
    )
    service = AssetService(page_gateway=gateway, http_fetcher_factory=lambda **_: http_fetcher)

    snapshot = await service.fetch(
        AssetRequest(
            source="sehuatang",
            url="https://img.example.com/gallery-1.jpg",
            purpose="gallery",
            session_key="sehuatang:sehuatang.org",
            prefer_session=True,
        )
    )

    assert snapshot.ok is False
    assert snapshot.status == 403
    assert snapshot.content_type == "text/html"
    assert snapshot.final_url == "https://img.example.com/login"
    assert snapshot.body == b"login page"
    assert snapshot.errors == ["http_403"]
