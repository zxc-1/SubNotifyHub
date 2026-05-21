from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from crawler.models.types import Item
from crawler.pipeline import job_persist_flow
from web_access.models import AssetSnapshot

asset_service_module = importlib.import_module("web_access.asset_service")


@dataclass
class _FakeAssetService:
    calls: list[Any]

    async def fetch(self, request):  # type: ignore[no-untyped-def]
        self.calls.append(request)
        return AssetSnapshot(
            ok=True,
            mode="http",
            status=200,
            content_type="image/jpeg",
            body=b"jpeg-bytes",
            final_url=request.url,
            metadata={"transport": "http"},
            errors=[],
        )


@pytest.mark.asyncio
async def test_download_cover_uses_fetch_meta_session_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[Any] = []
    service = _FakeAssetService(calls)
    monkeypatch.setattr(asset_service_module, "get_or_create_asset_service", lambda _ctx: service)
    item = Item(
        source="x1080x",
        external_id="1030288",
        detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
        publish_date="2026-05-20",
        section="中文字幕",
        cover_url="https://img.example/cover.jpg",
        raw={"fetch_meta": {"session_key": "x1080x:agaghhh.cc", "solver_name": "cloudflare_js"}},
    )

    await job_persist_flow.download_cover_if_needed(
        {"cover_download_enabled": True, "cover_dir": str(tmp_path)},
        item,
    )

    assert item.cover_path
    assert Path(item.cover_path).read_bytes() == b"jpeg-bytes"
    assert len(calls) == 1
    request = calls[0]
    assert request.session_key == "x1080x:agaghhh.cc"
    assert request.prefer_session is True
    assert request.referer == item.detail_url
