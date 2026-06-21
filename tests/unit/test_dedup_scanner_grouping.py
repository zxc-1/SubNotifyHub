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
