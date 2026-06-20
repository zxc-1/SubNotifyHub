from __future__ import annotations

from services.dedup.core.duplicate_detector import DuplicateDetector
from services.dedup.models import MediaFile


def test_similarity_grouping_skips_empty_normalized_names() -> None:
    detector = DuplicateDetector()
    files = [
        MediaFile(file_id="a", path="/{tmdb-111}.mkv", name="{tmdb-111}.mkv", size=1000),
        MediaFile(file_id="b", path="/{tmdb-222}.mkv", name="{tmdb-222}.mkv", size=1000),
    ]

    result = detector.detect(files)

    assert result.groups == []
    assert result.duplicate_files == 0
