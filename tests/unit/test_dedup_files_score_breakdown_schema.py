from __future__ import annotations

from types import SimpleNamespace

import pytest

import services.dedup as dedup_module
from services.dedup.api import files as files_api


@pytest.mark.asyncio
async def test_file_detail_normalizes_score_breakdown_to_response_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FileOps:
        async def get_file_detail(self, task_id: str | None, file_id: str) -> SimpleNamespace:
            return SimpleNamespace(
                file_id=file_id,
                path="/movies/demo.mkv",
                name="demo.mkv",
                size=1024,
                sha1="sha1-demo",
                pick_code="pick-demo",
                resolution="1080p",
                codec="H264",
                source="WEB-DL",
                quality_score=44.0,
                is_recommended=False,
                is_adult=False,
                data_source="115",
                score_breakdown={"分辨率": 22.0, "编码": 12.0, "来源": 10.0},
                subtitle_type=None,
                mosaic_status=None,
                studio=None,
                hdr_type="HDR10",
                audio_format="AAC",
                release_group="GROUP",
                group_id="group-1",
                group_title="Demo",
                thumbnail_url=None,
            )

    monkeypatch.setattr(dedup_module, "get_index_service", lambda: _FileOps(), raising=False)

    result = await files_api.get_file_detail(
        SimpleNamespace(),
        file_id="file-1",
        task_id=None,
        user="admin",
    )

    files_api.GetFileDetailResponse.model_validate(result)
    assert result["data"]["score_breakdown"] == {
        "total": 44.0,
        "details": {"分辨率": 22.0, "编码": 12.0, "来源": 10.0},
        "resolution_score": 22.0,
        "codec_score": 12.0,
        "source_score": 10.0,
        "hdr_score": 0.0,
        "audio_score": 0.0,
        "release_group_score": 0.0,
        "subtitle_score": 0.0,
        "mosaic_score": 0.0,
        "studio_score": 0.0,
        "special_tags_score": 0.0,
    }
