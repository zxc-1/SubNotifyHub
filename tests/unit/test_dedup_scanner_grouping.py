from __future__ import annotations

import importlib
from types import SimpleNamespace


def test_create_duplicate_group_records_best_and_worst_scores() -> None:
    grouping_module = importlib.import_module("services.dedup.services.scanner_grouping")
    from services.dedup.models.media import MediaFile

    files = [
        MediaFile(file_id="f-low", path="/media/low.mkv", name="low.mkv", size=100, data_source="115"),
        MediaFile(file_id="f-high", path="/media/high.mkv", name="high.mkv", size=200, data_source="115"),
    ]

    class _FakeScorer:
        def score(self, media_file: MediaFile) -> tuple[float, dict]:
            scores = {
                "f-low": 12.5,
                "f-high": 34.5,
            }
            return scores[media_file.file_id], {}

        def recommend_keep(self, group: SimpleNamespace) -> MediaFile:
            return next(file for file in group.files if file.file_id == "f-high")

    scanner = SimpleNamespace(_quality_scorer=_FakeScorer())

    group = grouping_module.create_duplicate_group(scanner, files, match_type="media_id", is_exact_duplicate=False)

    assert group.recommended_file_id == "f-high"
    assert group.best_score == 34.5
    assert group.worst_score == 12.5


def test_create_duplicate_group_persists_normal_score_breakdown_fields() -> None:
    grouping_module = importlib.import_module("services.dedup.services.scanner_grouping")
    from services.dedup.models.media import MediaFile

    details = {
        "分辨率": 30.0,
        "编码": 18.0,
        "来源": 16.0,
        "HDR": 8.0,
        "音轨": 9.0,
        "大小/发布组": 10.0,
    }
    files = [
        MediaFile(file_id="f-low", path="/media/demo.720p.mkv", name="demo.720p.mkv", size=100, data_source="115"),
        MediaFile(file_id="f-high", path="/media/demo.2160p.mkv", name="demo.2160p.mkv", size=200, data_source="115"),
    ]

    class _FakeScorer:
        def score(self, media_file: MediaFile) -> tuple[float, dict[str, float]]:
            if media_file.file_id == "f-high":
                return 91.0, details
            return 10.0, {"分辨率": 10.0}

        def recommend_keep(self, group: SimpleNamespace) -> MediaFile:
            return next(file for file in group.files if file.file_id == "f-high")

    group = grouping_module.create_duplicate_group(
        SimpleNamespace(_quality_scorer=_FakeScorer()),
        files,
        match_type="media_id",
        is_exact_duplicate=False,
    )

    scored = next(file for file in group.files if file.file_id == "f-high")
    assert scored.score_breakdown is not None
    assert scored.score_breakdown.total == 91.0
    assert scored.score_breakdown.details == details
    assert scored.score_breakdown.resolution_score == 30.0
    assert scored.score_breakdown.codec_score == 18.0
    assert scored.score_breakdown.source_score == 16.0
    assert scored.score_breakdown.hdr_score == 8.0
    assert scored.score_breakdown.audio_score == 9.0
    assert scored.score_breakdown.release_group_score == 10.0
    assert scored.score_breakdown.subtitle_score == 0.0


def test_create_duplicate_group_persists_adult_score_breakdown_fields() -> None:
    grouping_module = importlib.import_module("services.dedup.services.scanner_grouping")
    from services.dedup.models.media import MediaFile

    details = {
        "字幕": 25.0,
        "马赛克": 20.0,
        "分辨率": 15.0,
        "画质来源": 12.0,
        "片商": 9.0,
        "特殊标签": 8.0,
    }
    files = [
        MediaFile(
            file_id="adult-low",
            path="/media/ABP-001-low.mkv",
            name="ABP-001-low.mkv",
            size=100,
            data_source="115",
            is_adult=True,
        ),
        MediaFile(
            file_id="adult-high",
            path="/media/ABP-001-high.mkv",
            name="ABP-001-high.mkv",
            size=200,
            data_source="115",
            is_adult=True,
        ),
    ]

    class _FakeScorer:
        def score(self, media_file: MediaFile) -> tuple[float, dict[str, float]]:
            if media_file.file_id == "adult-high":
                return 89.0, details
            return 10.0, {"字幕": 10.0}

        def recommend_keep(self, group: SimpleNamespace) -> MediaFile:
            return next(file for file in group.files if file.file_id == "adult-high")

    group = grouping_module.create_duplicate_group(
        SimpleNamespace(_quality_scorer=_FakeScorer()),
        files,
        match_type="media_id",
        is_exact_duplicate=False,
    )

    scored = next(file for file in group.files if file.file_id == "adult-high")
    assert scored.score_breakdown is not None
    assert scored.score_breakdown.total == 89.0
    assert scored.score_breakdown.details == details
    assert scored.score_breakdown.subtitle_score == 25.0
    assert scored.score_breakdown.mosaic_score == 20.0
    assert scored.score_breakdown.resolution_score == 15.0
    assert scored.score_breakdown.source_score == 12.0
    assert scored.score_breakdown.studio_score == 9.0
    assert scored.score_breakdown.special_tags_score == 8.0
    assert scored.score_breakdown.codec_score == 0.0
