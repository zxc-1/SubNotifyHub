from __future__ import annotations

import pytest

from crawler.utils import web_access_assets


class _FakeAssetService:
    def __init__(self) -> None:
        self.requests: list[object] = []

    async def fetch(self, request):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        return type(
            "_Snapshot",
            (),
            {
                "ok": True,
                "mode": "http",
                "status": 200,
                "content_type": "text/plain",
                "body": b"asset-body",
                "final_url": request.url,
                "metadata": {"transport": "http"},
                "errors": [],
            },
        )()


@pytest.mark.asyncio
async def test_fetch_asset_bytes_delegates_to_asset_service_with_session(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakeAssetService()
    monkeypatch.setattr(web_access_assets, "get_or_create_asset_service", lambda ctx: service)

    body, meta = await web_access_assets.fetch_asset_bytes(
        {},
        source="x1080x",
        url="https://agaghhh.cc/data/attachment/forum/cover.jpg",
        purpose="cover",
        referer="https://agaghhh.cc/forum.php?mod=viewthread&tid=123",
        session_key="x1080x:agaghhh.cc",
    )

    assert body == b"asset-body"
    request = service.requests[0]
    assert request.source == "x1080x"
    assert request.purpose == "cover"
    assert request.referer == "https://agaghhh.cc/forum.php?mod=viewthread&tid=123"
    assert request.session_key == "x1080x:agaghhh.cc"
    assert request.prefer_session is True
    assert meta["fetcher"] == "web_access_asset"
    assert meta["chain"] == "web_access_asset"
    assert meta["asset_transport"] == "http"
    assert meta["content_type"] == "text/plain"


@pytest.mark.asyncio
async def test_fetch_asset_bytes_keeps_explicit_session_key_when_url_host_differs(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakeAssetService()
    monkeypatch.setattr(web_access_assets, "get_or_create_asset_service", lambda ctx: service)

    await web_access_assets.fetch_asset_bytes(
        {},
        source="t66y",
        url="https://rmdown.com/download.php?action=magnet&ref=abc&reff=def",
        purpose="rmdown_magnet",
        referer="https://www.rmdown.com/link.php?hash=abc",
        session_key="t66y:www.rmdown.com",
    )

    request = service.requests[0]
    assert request.session_key == "t66y:www.rmdown.com"
    assert request.prefer_session is True


def test_asset_snapshot_meta_marks_rmdown_challenge_page_as_blocker() -> None:
    snapshot = type(
        "_Snapshot",
        (),
        {
            "ok": True,
            "mode": "http",
            "status": 200,
            "content_type": "text/html",
            "body": b"<html><head><title>Just a moment...</title></head><body>Verify you are human Cloudflare</body></html>",
            "final_url": "https://rmdown.com/download.php?action=magnet&ref=abc&reff=def",
            "metadata": {"transport": "http"},
            "errors": [],
        },
    )()

    meta = web_access_assets.asset_snapshot_meta(
        snapshot,
        url="https://rmdown.com/download.php?action=magnet&ref=abc&reff=def",
        session_key="t66y:www.rmdown.com",
    )

    assert meta["success"] is False
    assert meta["blocker"] == "challenge"
    assert meta["page_state"] == "challenge"
    assert "challenge_page" in meta["signals"]


def test_page_session_key_uses_source_and_url_host() -> None:
    assert web_access_assets.page_session_key("t66y", "https://www.rmdown.com/link.php?hash=abc") == "t66y:www.rmdown.com"
    assert web_access_assets.page_session_key("x1080x", "not-a-url") == "x1080x:site"
