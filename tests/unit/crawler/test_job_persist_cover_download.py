from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from crawler.models.types import Item
from crawler.pipeline import job_persist_flow


class _FakeAssetService:
    def __init__(self, payload: bytes = b"cover-bytes") -> None:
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
                "mode": "http",
                "status": 200,
                "content_type": "image/jpeg",
                "body": self.payload,
                "final_url": request.url,
                "metadata": {"transport": "http"},
                "errors": [],
            },
        )()


@pytest.mark.asyncio
async def test_download_cover_if_needed_reuses_x1080x_page_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_asset_service = _FakeAssetService()
    monkeypatch.setattr(job_persist_flow, "resolve_file_with_data_fallback", lambda *args, **kwargs: (str(tmp_path), str(tmp_path)))

    asset_service_module = importlib.import_module("web_access.asset_service")

    monkeypatch.setattr(asset_service_module, "get_or_create_asset_service", lambda ctx: fake_asset_service)

    item = Item(
        source="x1080x",
        external_id="1030288",
        detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
        publish_date="2026-05-19",
        section="中文字幕",
        cover_url="https://agaghhh.cc/data/attachment/forum/cover.jpg",
        raw={"fetch_meta": {"session_key": "x1080x:agaghhh.cc"}},
    )
    ctx: dict[str, object] = {"cover_download_enabled": True, "cover_dir": str(tmp_path)}

    await job_persist_flow.download_cover_if_needed(ctx, item)

    assert fake_asset_service.calls == [
        {
            "source": "x1080x",
            "url": "https://agaghhh.cc/data/attachment/forum/cover.jpg",
            "purpose": "cover",
            "referer": "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
            "session_key": "x1080x:agaghhh.cc",
            "prefer_session": True,
        }
    ]
    assert item.cover_path
    assert Path(item.cover_path).exists()
