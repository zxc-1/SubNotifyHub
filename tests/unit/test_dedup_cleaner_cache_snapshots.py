from __future__ import annotations

import pytest

from services.dedup.models import CleanRequest, DuplicateGroup, MediaFile
from services.dedup.services.cleaner import Cleaner


def _media_file(*, file_id: str, path: str, size: int, recommended: bool = False) -> MediaFile:
    return MediaFile(
        file_id=file_id,
        path=path,
        name=path.rsplit("/", 1)[-1],
        size=size,
        is_recommended=recommended,
    )


@pytest.mark.asyncio
async def test_cleaner_cache_ingest_detaches_from_caller_mutations() -> None:
    cleaner = Cleaner()

    file_one = _media_file(file_id="file-1", path="/media/a.mkv", size=100)
    file_two = _media_file(file_id="file-2", path="/media/b.mkv", size=200)
    cleaner.set_file_cache([file_one, file_two])

    group = DuplicateGroup(
        group_id="group-1",
        media_title="Title",
        media_id="tmdb-1",
        media_type="movie",
        files=[file_one, file_two],
        recommended_file_id="file-1",
        file_count=2,
        total_size=300,
        reclaimable_size=200,
    )
    cleaner.set_group_cache([group])

    file_one.path = "/tampered/a.mkv"
    file_one.size = 999
    file_two.is_recommended = True
    group.group_id = "group-tampered"
    group.files[1].path = "/tampered/b.mkv"

    result = await cleaner.preview_clean(CleanRequest(file_ids=["file-2"], action="trash", dry_run=True))

    assert result.success_count == 1
    assert result.file_details[0].path == "/media/b.mkv"
    assert result.file_details[0].size == 200
    assert result.affected_groups == ["group-1"]
