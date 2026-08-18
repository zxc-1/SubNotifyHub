from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.dedup.models.clean_plan import CleanRequest
from services.dedup.models.media import MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.clean_plan_service import CleanPlanService, CleanPlanValidationError
from services.dedup.services.local_quarantine import LocalQuarantine, QuarantinePolicyError
from services.dedup.stores.clean_plan_store import CleanPlanStore


def write_strm(root: Path, name: str, target_url: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(f"{target_url}\n", encoding="utf-8")
    return path


class FakeIndex:
    def __init__(self, files: list[MediaFile]) -> None:
        self.files = {file.file_id: file for file in files}

    async def get_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        assert task_id == "scan-1"
        return self.files.get(file_id)


class FakeResolver:
    def __init__(self, values: dict[str, MediaProvenance]) -> None:
        self.values = values

    async def resolve(self, file: MediaFile, *, task_id: str | None = None) -> MediaProvenance:
        assert task_id == "scan-1"
        return self.values[file.file_id]


def _service_for(
    tmp_path: Path,
    *,
    files: list[MediaFile],
    provenances: dict[str, MediaProvenance],
) -> CleanPlanService:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir(exist_ok=True)
    quarantine_root.mkdir(exist_ok=True)
    return CleanPlanService(
        index=FakeIndex(files),
        resolver=FakeResolver(provenances),
        store=CleanPlanStore(tmp_path / "dedup.db"),
        quarantine=LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root),
        clock=lambda: datetime(2026, 8, 16, tzinfo=timezone.utc),
        id_factory=lambda: "plan-1",
    )


@pytest.mark.asyncio
async def test_preview_contains_remote_and_local_steps_without_executing_them(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    strm = write_strm(media_root, "Movie.strm", "https://media.example/play?fileId=42&shareCode=account-a")
    file = MediaFile(file_id="emby:9", path=str(strm), name=strm.name, size=strm.stat().st_size, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path=str(strm.resolve()),
        playback_identity="account-a:42",
        cloud115_file_id="42",
        cloud115_parent_cid=7,
        emby_item_id="9",
        ownership="owned",
    )
    service = _service_for(tmp_path, files=[file], provenances={file.file_id: provenance})

    plan = await service.preview(
        CleanRequest(
            file_ids=("emby:9",),
            action="trash",
            local_action="quarantine",
            task_id="scan-1",
        )
    )

    assert plan.plan_id == "plan-1"
    assert plan.items[0].remote_action == "trash"
    assert plan.items[0].local_action == "quarantine"
    assert plan.items[0].status == "planned"
    assert plan.summary.remote_items == 1
    assert plan.summary.local_items == 1
    assert strm.exists()
    assert plan.items[0].quarantine_path is not None
    assert not Path(plan.items[0].quarantine_path).exists()
    assert await service.load("plan-1") == plan


@pytest.mark.asyncio
async def test_shared_reference_blocks_remote_but_can_plan_local_quarantine(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    strm = write_strm(media_root, "Shared.strm", "https://media.example/play?fileId=77&shareCode=foreign-share")
    file = MediaFile(file_id="emby:77", path=str(strm), name=strm.name, size=strm.stat().st_size, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path=str(strm.resolve()),
        playback_identity="foreign-share:77",
        cloud115_file_id=None,
        cloud115_parent_cid=None,
        emby_item_id="77",
        ownership="shared_reference",
    )
    service = _service_for(tmp_path, files=[file], provenances={file.file_id: provenance})

    plan = await service.preview(CleanRequest(file_ids=(file.file_id,), action="trash", local_action="quarantine", task_id="scan-1"))

    assert plan.items[0].allowed is True
    assert plan.items[0].remote_action == "blocked"
    assert plan.items[0].local_action == "quarantine"
    assert plan.items[0].warnings == ("REMOTE_OWNERSHIP_UNVERIFIED",)
    assert plan.summary.remote_items == 0


@pytest.mark.asyncio
async def test_missing_remote_source_can_only_plan_local_quarantine(tmp_path: Path) -> None:
    media_root = tmp_path / "media" / "emby" / "TV" / "Season 01"
    strm = write_strm(media_root, "Show.S01E01.strm", "https://media.example/play?fileId=missing-pick-code")
    file = MediaFile(file_id="emby:missing", path=str(strm), name=strm.name, size=strm.stat().st_size, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path=str(strm.resolve()),
        playback_identity="account-a:missing-pick-code",
        cloud115_file_id=None,
        cloud115_parent_cid=None,
        emby_item_id="missing",
        ownership="unresolved",
    )
    service = _service_for(tmp_path, files=[file], provenances={file.file_id: provenance})

    plan = await service.preview(CleanRequest(file_ids=(file.file_id,), action="trash", local_action="quarantine", task_id="scan-1"))

    item = plan.items[0]
    assert item.allowed is True
    assert item.remote_action == "blocked"
    assert item.local_action == "quarantine"
    assert item.provenance.cloud115_file_id is None
    assert item.warnings == ("REMOTE_OWNERSHIP_UNVERIFIED",)
    assert plan.summary.remote_items == 0
    assert plan.summary.local_items == 1


@pytest.mark.asyncio
async def test_quarantine_policy_failure_blocks_remote_action(tmp_path: Path) -> None:
    file = MediaFile(file_id="emby:9", path="/media/Movie.strm", name="Movie.strm", size=10, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path="/media/Movie.strm",
        playback_identity="account-a:42",
        cloud115_file_id="42",
        cloud115_parent_cid=7,
        emby_item_id="9",
        ownership="owned",
    )

    class _FailingQuarantine:
        async def preview(self, strm_path: str, plan_id: str) -> object:  # noqa: ARG002
            raise QuarantinePolicyError("LOCAL_PATH_OUTSIDE_ROOT")

    service = CleanPlanService(
        index=FakeIndex([file]),
        resolver=FakeResolver({file.file_id: provenance}),
        store=CleanPlanStore(tmp_path / "dedup.db"),
        quarantine=_FailingQuarantine(),  # type: ignore[arg-type]
        id_factory=lambda: "plan-quarantine-failure",
    )

    plan = await service.preview(CleanRequest(file_ids=(file.file_id,), action="trash", local_action="quarantine", task_id="scan-1"))

    item = plan.items[0]
    assert item.allowed is False
    assert item.remote_action == "blocked"
    assert item.local_action == "blocked"
    assert "LOCAL_PATH_OUTSIDE_ROOT" in item.warnings


@pytest.mark.asyncio
async def test_preview_binds_latest_task_id_before_execution(tmp_path: Path) -> None:
    file = MediaFile(file_id="emby:9", path="/media/Movie.mkv", name="Movie.mkv", size=10, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path=None,
        playback_identity=None,
        cloud115_file_id="42",
        cloud115_parent_cid=7,
        emby_item_id="9",
        ownership="owned",
    )
    index = FakeIndex([file])
    index.state = lambda task_id: _ready_state(task_id)  # type: ignore[attr-defined]
    service = CleanPlanService(
        index=index,
        resolver=FakeResolver({file.file_id: provenance}),
        store=CleanPlanStore(tmp_path / "dedup.db"),
        quarantine=object(),  # type: ignore[arg-type]
        id_factory=lambda: "plan-bound-task",
    )

    plan = await service.preview(CleanRequest(file_ids=(file.file_id,), action="trash", local_action="none"))

    assert plan.task_id == "scan-1"
    assert plan.request.task_id == "scan-1"


@pytest.mark.asyncio
async def test_preview_rejects_explicit_task_when_index_is_not_ready(tmp_path: Path) -> None:
    file = MediaFile(file_id="emby:9", path="/media/Movie.mkv", name="Movie.mkv", size=10, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path=None,
        playback_identity=None,
        cloud115_file_id="42",
        cloud115_parent_cid=7,
        emby_item_id="9",
        ownership="owned",
    )
    index = FakeIndex([file])

    async def _stale_state(task_id: str | None) -> SimpleNamespace:
        return SimpleNamespace(task_id=task_id, status="stale")

    index.state = _stale_state  # type: ignore[attr-defined]
    service = CleanPlanService(
        index=index,
        resolver=FakeResolver({file.file_id: provenance}),
        store=CleanPlanStore(tmp_path / "dedup.db"),
        quarantine=object(),  # type: ignore[arg-type]
    )

    with pytest.raises(CleanPlanValidationError) as exc_info:
        await service.preview(CleanRequest(file_ids=(file.file_id,), action="trash", local_action="none", task_id="scan-missing"))

    assert exc_info.value.code == "NO_SCAN_RESULT"


@pytest.mark.asyncio
async def test_preview_rejects_when_latest_index_snapshot_is_not_ready(tmp_path: Path) -> None:
    file = MediaFile(file_id="emby:9", path="/media/Movie.mkv", name="Movie.mkv", size=10, data_source="emby")
    provenance = MediaProvenance(
        data_source="emby",
        strm_path=None,
        playback_identity=None,
        cloud115_file_id="42",
        cloud115_parent_cid=7,
        emby_item_id="9",
        ownership="owned",
    )
    index = FakeIndex([file])

    async def _stale_state(task_id: str | None) -> SimpleNamespace:
        return SimpleNamespace(task_id=task_id, status="stale")

    index.state = _stale_state  # type: ignore[attr-defined]
    service = CleanPlanService(
        index=index,
        resolver=FakeResolver({file.file_id: provenance}),
        store=CleanPlanStore(tmp_path / "dedup.db"),
        quarantine=object(),  # type: ignore[arg-type]
    )

    with pytest.raises(CleanPlanValidationError) as exc_info:
        await service.preview(CleanRequest(file_ids=(file.file_id,), action="trash", local_action="none"))

    assert exc_info.value.code == "NO_SCAN_RESULT"


async def _ready_state(task_id: str | None) -> SimpleNamespace:
    assert task_id is None
    return SimpleNamespace(task_id="scan-1", status="ready")


@pytest.mark.parametrize(
    ("clean_request", "code"),
    [
        (CleanRequest(file_ids=(), action="trash"), "FILE_IDS_REQUIRED"),
        (CleanRequest(file_ids=("a", "a"), action="trash"), "DUPLICATE_FILE_IDS"),
        (CleanRequest(file_ids=("a",), action="delete"), "PERMANENT_DELETE_UNSUPPORTED"),
        (CleanRequest(file_ids=("a",), action="move", target_dir="abc"), "TARGET_CID_REQUIRED"),
        (CleanRequest(file_ids=("a",), action="trash", local_action="delete"), "LOCAL_ACTION_INVALID"),
    ],
)
def test_validate_request_returns_stable_codes(clean_request: CleanRequest, code: str) -> None:
    with pytest.raises(CleanPlanValidationError) as exc_info:
        CleanPlanService._validate_request(clean_request)
    assert exc_info.value.code == code
