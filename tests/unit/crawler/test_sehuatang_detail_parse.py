from __future__ import annotations

from pathlib import Path

import pytest

from crawler.models.types import Candidate
from crawler.plugins import sehuatang as sehuatang_module
from crawler.plugins.sehuatang import SehuatangPlugin

_FIXTURES = Path(__file__).parent / "fixtures" / "sehuatang"


def _read(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


class _FakeAssetService:
    def __init__(self, payload: bytes = b"image-bytes") -> None:
        self.payload = payload
        self.calls: list[dict[str, object]] = []

    async def fetch(self, request):  # type: ignore[no-untyped-def]
        self.calls.append(
            {
                "source": request.source,
                "url": request.url,
                "purpose": request.purpose,
                "referer": request.referer,
                "session_key": request.session_key,
                "prefer_session": request.prefer_session,
            }
        )
        return type(
            "_AssetSnapshot",
            (),
            {
                "ok": True,
                "mode": "stealth",
                "status": 200,
                "content_type": "image/jpeg",
                "body": self.payload,
                "final_url": request.url,
                "metadata": {"fetcher": "asset_service"},
                "errors": [],
            },
        )()


def _ctx(tmp_path: Path, *, download_enabled: bool = False) -> dict[str, object]:
    return {
        "sehuatang_domain": "https://sehuatang.org",
        "sehuatang_section_map": {"国产原创": 2},
        "cover_download_enabled": download_enabled,
        "network_timeout_s": 15,
        "network_user_agent": "Mozilla/5.0 Test",
        "network_proxy_url": "",
        "cover_dir": str(tmp_path),
    }


def _candidate() -> Candidate:
    return Candidate(
        external_id="1001",
        detail_url="https://sehuatang.org/forum.php?mod=viewthread&tid=1001&page=1",
        meta={"section": "国产原创", "publish_date": "2026-03-10", "title": "候选标题"},
    )


@pytest.mark.asyncio
async def test_fetch_detail_extracts_title_magnet_cover_and_size(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=False))

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("thread_detail_ok.html"), {"fetcher": "http", "chain": "http", "challenge_seen": False}

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    item = await plugin.fetch_detail(_ctx(tmp_path, download_enabled=False), _candidate())
    assert item.title == "SSIS-001 测试详情页标题"
    assert item.magnet == "magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678&dn=test"
    assert item.size_mb == 1536
    assert item.cover_url == "https://img.example.com/cover.jpg"
    assert item.preview_urls == []
    assert item.raw["gallery"] == ["https://img.example.com/gallery-1.jpg"]


@pytest.mark.asyncio
async def test_fetch_detail_records_success_page_state_when_web_access_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=False))

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("thread_detail_ok.html"), {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": True,
            "blocker": "success",
            "page_state": "success",
            "status": 200,
            "final_url": url,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    ctx = _ctx(tmp_path, download_enabled=False)
    await plugin.fetch_detail(ctx, _candidate())

    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert len(attempts) == 1
    assert attempts[0].page_state == "success"


@pytest.mark.asyncio
async def test_fetch_detail_raises_clear_error_for_login_wall(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=False))

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("thread_detail_login_wall.html"), {"fetcher": "browser", "chain": "browser", "challenge_seen": False}

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="登录墙/隐藏内容拦截"):
        await plugin.fetch_detail(_ctx(tmp_path, download_enabled=False), _candidate())


@pytest.mark.asyncio
async def test_fetch_detail_raises_access_blocker_before_parse_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=False))

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return "", {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": False,
            "blocker": "circuit_open",
            "page_state": "circuit_open",
            "signals": ["challenge", "circuit_open"],
            "final_url": url,
            "status": None,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    ctx = _ctx(tmp_path, download_enabled=False)
    with pytest.raises(RuntimeError, match="circuit_open"):
        await plugin.fetch_detail(ctx, _candidate())

    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert len(attempts) == 1
    assert attempts[0].page_state == "circuit_open"


@pytest.mark.asyncio
async def test_fetch_detail_raises_missing_magnet_at_plugin_boundary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=False))

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("thread_detail_no_magnet.html"), {
            "fetcher": "http",
            "chain": "http",
            "challenge_seen": False,
            "success": True,
            "blocker": "success",
            "status": 200,
            "final_url": url,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="未解析到 magnet"):
        await plugin.fetch_detail(_ctx(tmp_path, download_enabled=False), _candidate())


@pytest.mark.asyncio
async def test_fetch_detail_raises_access_blocker_for_partial_render(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=False))

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return "<html><body><div id='app'>loading</div></body></html>", {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": False,
            "blocker": "partial_render",
            "page_state": "partial_render",
            "signals": ["selector_not_found"],
            "final_url": url,
            "status": 200,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="partial_render"):
        await plugin.fetch_detail(_ctx(tmp_path, download_enabled=False), _candidate())


@pytest.mark.asyncio
async def test_fetch_detail_downloads_cover_with_detail_referer(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DIR", str(tmp_path))
    plugin = SehuatangPlugin(_ctx(tmp_path, download_enabled=True))
    fake_asset_service = _FakeAssetService()

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("thread_detail_ok.html"), {"fetcher": "browser", "chain": "browser", "challenge_seen": False}

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)
    monkeypatch.setattr(sehuatang_module, "get_or_create_asset_service", lambda ctx: fake_asset_service)

    item = await plugin.fetch_detail(_ctx(tmp_path, download_enabled=True), _candidate())
    assert fake_asset_service.calls and fake_asset_service.calls[0]["referer"] == _candidate().detail_url
    assert fake_asset_service.calls[0]["prefer_session"] is True
    assert item.cover_path
    assert Path(item.cover_path).exists()
