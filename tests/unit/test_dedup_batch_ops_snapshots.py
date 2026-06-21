from __future__ import annotations

from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.batch_ops import BatchOpsService, BatchSelectCriteria


def test_select_files_returns_isolated_mediafile_snapshots() -> None:
    file_one = MediaFile(file_id="f-1", path="/media/a.mkv", name="a.mkv", size=100, is_recommended=True)
    file_two = MediaFile(file_id="f-2", path="/media/b.mkv", name="b.mkv", size=200)
    group = DuplicateGroup(
        group_id="g-1",
        media_title="Title",
        media_id="tmdb-1",
        media_type="movie",
        files=[file_one, file_two],
        recommended_file_id="f-1",
        file_count=2,
        total_size=300,
        reclaimable_size=200,
    )

    service = BatchOpsService()
    result = service.select_files([group], BatchSelectCriteria(select_non_recommended=True))

    assert len(result.selected_files) == 1
    result.selected_files[0].path = "/tampered/path.mkv"
    result.selected_files[0].is_recommended = True

    assert group.files[1].path == "/media/b.mkv"
    assert not group.files[1].is_recommended
