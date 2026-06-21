from __future__ import annotations

from services.dedup.core.similarity import SimilarityMatcher
from services.dedup.models import MediaFile


def test_find_similar_uses_name_when_path_is_empty() -> None:
    matcher = SimilarityMatcher(threshold=0.8)
    target = MediaFile(file_id="a", path="", name="Movie.Title.2160p.mkv", size=1000)
    candidate = MediaFile(file_id="b", path="", name="Movie.Title.1080p.mkv", size=1000)

    matches = matcher.find_similar(target, [candidate])

    assert [match.file.file_id for match in matches] == ["b"]
