from __future__ import annotations

import asyncio
from typing import Optional

from services.dedup.models import BatchCleanRequest as ModelBatchCleanRequest
from services.dedup.models import CleanFileDetail, CleanResult, DuplicateGroup, MediaFile
from services.dedup.services.batch_ops import BatchCleanRequest, BatchOpsService


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _file(file_id: str, *, recommended: bool) -> MediaFile:
    return MediaFile(
        file_id=file_id,
        path=f"/scan/{file_id}.mkv",
        name=f"{file_id}.mkv",
        size=100,
        is_recommended=recommended,
    )


def test_clean_all_non_recommended_passes_selected_file_metadata_to_cleaner() -> None:
    async def _go() -> None:
        seen_cache: dict[str, MediaFile] | None = None

        group = DuplicateGroup(
            group_id="group-1",
            media_title="Movie",
            media_id="movie-1",
            media_type="movie",
            match_type="exact",
            file_count=2,
            total_size=200,
            reclaimable_size=100,
            files=[_file("keep", recommended=True), _file("clean-me", recommended=False)],
            recommended_file_id="keep",
            best_score=90,
            worst_score=40,
            is_exact_duplicate=True,
        )

        class Cleaner:
            async def clean_files(self, request, file_cache: Optional[dict[str, MediaFile]] = None) -> CleanResult:
                nonlocal seen_cache
                seen_cache = file_cache
                assert request.file_ids == ["clean-me"]
                return CleanResult(success_count=1, released_size=100)

        service = BatchOpsService()
        service._cleaner = Cleaner()

        result = await service.clean_all_non_recommended([group], action="trash")

        assert result.success_count == 1
        assert seen_cache is not None
        assert seen_cache["clean-me"].path == "/scan/clean-me.mkv"

    _run(_go())


def test_batch_clean_preserves_richer_cleaner_context() -> None:
    async def _go() -> None:
        class Cleaner:
            async def preview_clean(self, request, file_cache: Optional[dict[str, MediaFile]] = None) -> CleanResult:  # noqa: ARG002
                return CleanResult(
                    success_count=1,
                    failed_count=0,
                    skipped_count=2,
                    released_size=123,
                    failed_files=[],
                    file_details=[
                        CleanFileDetail(
                            file_id="file-1",
                            path="/scan/file-1.mkv",
                            name="file-1.mkv",
                            size=123,
                            status="success",
                        )
                    ],
                    affected_groups=["group-1"],
                    is_dry_run=True,
                )

        service = BatchOpsService()
        service._cleaner = Cleaner()

        result = await service.batch_clean(
            BatchCleanRequest(file_ids=["file-1"], action="trash", dry_run=True),
        )

        assert result.success_count == 1
        assert result.failed_count == 0
        assert result.skipped_count == 2
        assert result.released_size == 123
        assert result.file_details[0].file_id == "file-1"
        assert result.affected_groups == ["group-1"]
        assert result.dry_run is True

    _run(_go())


def test_batch_clean_accepts_models_batch_clean_request_contract() -> None:
    async def _go() -> None:
        captured_task_id = object()

        class Cleaner:
            async def preview_clean(self, request, file_cache: Optional[dict[str, MediaFile]] = None) -> CleanResult:  # noqa: ARG002
                nonlocal captured_task_id
                captured_task_id = request.task_id
                assert request.file_ids == ["file-1"]
                assert request.action == "trash"
                return CleanResult(success_count=0, failed_count=0, released_size=0, is_dry_run=True)

        service = BatchOpsService()
        service._cleaner = Cleaner()

        result = await service.batch_clean(ModelBatchCleanRequest(file_ids=["file-1"], dry_run=True))

        assert result.dry_run is True
        assert captured_task_id is None

    _run(_go())
