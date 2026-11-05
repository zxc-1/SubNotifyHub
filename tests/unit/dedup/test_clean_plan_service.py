from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.dedup.integrations.cloud115_ops import BatchResult
from services.dedup.models.clean_plan import CleanRequest
from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.clean_executor import CleanExecutor
from services.dedup.services.clean_plan_service import CleanPlanService, CleanPlanValidationError
from services.dedup.services.index_service import IndexService
from services.dedup.services.local_quarantine import LocalQuarantine, QuarantinePolicyError
from services.dedup.stores.clean_plan_store import CleanPlanStore
from services.dedup.stores.result_index_store import ResultIndexStore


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

    async def get_kept_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        assert task_id == "scan-1"
        return None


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


# 修复分组前物化的旧快照里，同一部剧的不同集可能被并成一个重复组；重新扫描前清理必须拦下别的集。
# warning 和其它拦截原因一样给错误码，中文由前端 cleanPlanView 的 WARNING_TEXT 翻译。
_OTHER_EPISODE_WARNING = "DIFFERENT_EPISODE_FROM_KEPT"


def _owned_115_file(file_id: str, path: str, *, recommended: bool = False) -> MediaFile:
    return MediaFile(file_id=file_id, path=path, name=path.rsplit("/", 1)[-1], size=100, data_source="115", is_recommended=recommended)


def _owned_115_provenance(file_id: str) -> MediaProvenance:
    return MediaProvenance(
        data_source="115",
        strm_path=None,
        playback_identity=None,
        cloud115_file_id=file_id,
        cloud115_parent_cid=7,
        emby_item_id=None,
        ownership="owned",
        verified_account_identity="account-a",
    )


class FakeSnapshotIndex(FakeIndex):
    """旧快照：所有文件在同一个组，组里保留的是 kept。"""

    def __init__(self, kept: MediaFile, others: list[MediaFile]) -> None:
        super().__init__([kept, *others])
        self.kept = kept

    async def get_kept_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        assert task_id == "scan-1"
        return self.kept if file_id in self.files else None


def _guard_service(tmp_path: Path, kept: MediaFile, others: list[MediaFile]) -> CleanPlanService:
    files = [kept, *others]
    return CleanPlanService(
        index=FakeSnapshotIndex(kept, others),
        resolver=FakeResolver({file.file_id: _owned_115_provenance(file.file_id) for file in files}),
        store=CleanPlanStore(tmp_path / "dedup.db"),
        quarantine=object(),  # type: ignore[arg-type]
        id_factory=lambda: "plan-guard",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kept_path", "other_path"),
    [
        ("/tv/Show {tmdb-1399}/Season 1/Show.S01E02.2160p.mkv", "/tv/Show {tmdb-1399}/Season 1/Show.S01E03.1080p.mkv"),
        ("/tv/庆余年 [tmdbid=94029]/庆余年 第01集.2160p.mkv", "/tv/庆余年 [tmdbid=94029]/庆余年 第02集.1080p.mkv"),
        ("/tv/庆余年 {tmdb-94029}/Season 1/庆余年 第01集.mkv", "/tv/庆余年 {tmdb-94029}/Season 2/庆余年 第01集.mkv"),
        # 多集合一 vs 单集、上 vs 下、整期 vs 上、日期不同
        ("/tv/Show {tmdb-1399}/Season 1/Show.S01E01-E02.2160p.mkv", "/tv/Show {tmdb-1399}/Season 1/Show.S01E01.1080p.mkv"),
        ("/tv/综艺 {tmdb-1000}/综艺 第3期上.mp4", "/tv/综艺 {tmdb-1000}/综艺 第3期下.mp4"),
        ("/tv/综艺 {tmdb-1000}/综艺 第3期.mp4", "/tv/综艺 {tmdb-1000}/综艺 第3期上.mp4"),
        ("/tv/快乐大本营 {tmdb-1000}/快乐大本营 20190504.mp4", "/tv/快乐大本营 {tmdb-1000}/快乐大本营 20190511.mp4"),
        # 字幕组裸集号、季目录裸数字、正片 vs SP / 花絮
        ("/anime/芙莉莲 {tmdb-209867}/[Group] 芙莉莲 - 01 [1080p].mkv", "/anime/芙莉莲 {tmdb-209867}/[Group] 芙莉莲 - 02 [1080p].mkv"),
        ("/anime/芙莉莲 {tmdb-209867}/[Group][芙莉莲][01][1080P].mp4", "/anime/芙莉莲 {tmdb-209867}/[Group][芙莉莲][02][1080P].mp4"),
        ("/tv/Show {tmdb-1399}/Season 1/01.mp4", "/tv/Show {tmdb-1399}/Season 1/02.mp4"),
        ("/anime/芙莉莲 {tmdb-209867}/[Group] 芙莉莲 - 01 [1080p].mkv", "/anime/芙莉莲 {tmdb-209867}/[Group] 芙莉莲 - SP01 [1080p].mkv"),
        ("/tv/快乐大本营 {tmdb-1000}/快乐大本营 20190504.mp4", "/tv/快乐大本营 {tmdb-1000}/快乐大本营 20190504 花絮.mp4"),
    ],
)
async def test_preview_blocks_file_that_is_another_episode_than_the_kept_file(tmp_path: Path, kept_path: str, other_path: str) -> None:
    kept = _owned_115_file("1001", kept_path, recommended=True)
    other = _owned_115_file("1002", other_path)
    service = _guard_service(tmp_path, kept, [other])

    plan = await service.preview(CleanRequest(file_ids=(other.file_id,), action="trash", local_action="none", task_id="scan-1"))

    item = plan.items[0]
    assert item.allowed is False
    assert item.status == "blocked"
    assert item.remote_action == "blocked"
    assert item.local_action == "none"
    assert item.warnings == (_OTHER_EPISODE_WARNING,)
    assert item.provenance == _owned_115_provenance(other.file_id)
    assert plan.summary.executable_items == 0
    assert plan.summary.total_bytes == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kept_path", "other_path"),
    [
        ("/tv/Show {tmdb-1399}/Season 1/Show.S01E02.2160p.mkv", "/tv/Show {tmdb-1399}/Season 1/Show 第02集.1080p.mkv"),
        # 同一集换了命名：季目录裸数字、字幕组方括号 vs 横杠、日期写法、范围写法
        ("/tv/Show {tmdb-1399}/Season 1/Show.S01E01.2160p.mkv", "/tv/Show {tmdb-1399}/Season 1/01.mp4"),
        ("/anime/芙莉莲 {tmdb-209867}/[Group] 芙莉莲 - 05 [2160p].mkv", "/anime/芙莉莲 {tmdb-209867}/[Group][芙莉莲][05][1080P].mp4"),
        ("/tv/快乐大本营 {tmdb-1000}/快乐大本营 20190504.mp4", "/tv/快乐大本营 {tmdb-1000}/快乐大本营.2019-05-04.1080p.mp4"),
        ("/tv/Show {tmdb-1399}/Season 1/Show.S01E01-E02.2160p.mkv", "/tv/Show {tmdb-1399}/Season 1/Show.S01E01E02.1080p.mkv"),
    ],
)
async def test_preview_still_allows_other_version_of_the_kept_episode(tmp_path: Path, kept_path: str, other_path: str) -> None:
    kept = _owned_115_file("1001", kept_path, recommended=True)
    same_episode = _owned_115_file("1002", other_path)
    service = _guard_service(tmp_path, kept, [same_episode])

    plan = await service.preview(CleanRequest(file_ids=(same_episode.file_id,), action="trash", local_action="none", task_id="scan-1"))

    assert plan.items[0].allowed is True
    assert plan.items[0].remote_action == "trash"
    assert plan.items[0].warnings == ()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kept_path", "other_path"),
    [
        # 电影的不同版本：两边都没有集号，剩下的数字也一样
        ("/movies/Dune (2021) {tmdb-438631}/Dune.2021.2160p.mkv", "/movies/Dune (2021) {tmdb-438631}/Dune.2021.1080p.mkv"),
        ("/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010) 2160p.mkv", "/movies/Toy Story 3 (2010) {tmdb-10193}/玩具总动员3.1080p.mkv"),
        # 认不出集号、但只差分辨率的同名花絮
        ("/tv/Show {tmdb-1399}/Season 1/Show Preview 2160p.mkv", "/tv/Show {tmdb-1399}/Season 1/Show.Preview.1080p.mkv"),
        # 番号片的中字版和普通版、文件名带不带 tmdb 标签的同一部电影
        ("/av/SSIS-001/SSIS-001-C.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/movies/Fight Club (1999) {tmdb-550}/Fight Club (1999) {tmdb-550}.mkv", "/movies/Fight Club (1999) {tmdb-550}/Fight.Club.1999.1080p.mkv"),
    ],
)
async def test_preview_allows_other_version_when_neither_side_has_an_episode(tmp_path: Path, kept_path: str, other_path: str) -> None:
    kept = _owned_115_file("1001", kept_path, recommended=True)
    other = _owned_115_file("1002", other_path)
    service = _guard_service(tmp_path, kept, [other])

    plan = await service.preview(CleanRequest(file_ids=(other.file_id,), action="trash", local_action="none", task_id="scan-1"))

    assert plan.items[0].allowed is True
    assert plan.items[0].warnings == ()


# 旧快照里认不出集号的文件也可能被按 tmdb id 并进组：断定不了是同一份内容时不清理，中文由前端翻译。
_UNVERIFIED_WARNING = "EPISODE_UNVERIFIED_AGAINST_KEPT"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kept_path", "other_path"),
    [
        # 一边认得出集号、一边认不出：没法断定是同一集（修复前这种会被放行）
        ("/tv/Show {tmdb-1399}/Show.mkv", "/tv/Show {tmdb-1399}/Show.S01E03.mkv"),
        ("/tv/Show {tmdb-1399}/Season 1/Show.S01E12.mkv", "/tv/Show {tmdb-1399}/Season 1/Show.S01E12.5.mkv"),
        # 两边都认不出集号，剩下的数字 / 文字不同：裸集号、第N回、CD2、季目录里的不同花絮
        ("/anime/芙莉莲 {tmdb-209867}/芙莉莲 01.mp4", "/anime/芙莉莲 {tmdb-209867}/芙莉莲 02.mp4"),
        ("/tv/庆余年 {tmdb-94029}/庆余年 第01回.mkv", "/tv/庆余年 {tmdb-94029}/庆余年 第02回.mkv"),
        ("/movies/Kill Bill (2003) {tmdb-24}/Kill.Bill.CD1.mkv", "/movies/Kill Bill (2003) {tmdb-24}/Kill.Bill.CD2.mkv"),
        ("/tv/Show {tmdb-1399}/Season 1/Show Preview.mkv", "/tv/Show {tmdb-1399}/Season 1/Show Recap.mkv"),
        ("/movies/Dune (2021) {tmdb-438631}/Dune (2021).mkv", "/movies/Dune (2021) {tmdb-438631}/Extras/Trailer.mkv"),
        # 番号片的另一张光盘、FC2 的另一段，和正片放在一起的 -trailer
        ("/av/SSIS-001/SSIS-001-cd1.mp4", "/av/SSIS-001/SSIS-001-cd2.mp4"),
        ("/av/FC2-PPV-1234567/FC2-PPV-1234567-1.mp4", "/av/FC2-PPV-1234567/FC2-PPV-1234567-2.mp4"),
        ("/av/SSIS-001/SSIS-001-A.mp4", "/av/SSIS-001/SSIS-001-B.mp4"),
        ("/movies/Dune (2021) {tmdb-438631}/Dune (2021).mkv", "/movies/Dune (2021) {tmdb-438631}/Dune (2021)-trailer.mkv"),
    ],
)
async def test_preview_blocks_file_that_cannot_be_matched_to_the_kept_episode(tmp_path: Path, kept_path: str, other_path: str) -> None:
    kept = _owned_115_file("1001", kept_path, recommended=True)
    other = _owned_115_file("1002", other_path)
    service = _guard_service(tmp_path, kept, [other])

    plan = await service.preview(CleanRequest(file_ids=(other.file_id,), action="trash", local_action="none", task_id="scan-1"))

    item = plan.items[0]
    assert item.allowed is False
    assert item.status == "blocked"
    assert item.remote_action == "blocked"
    assert item.warnings == (_UNVERIFIED_WARNING,)
    assert plan.summary.executable_items == 0


@pytest.mark.asyncio
async def test_preview_allows_byte_identical_copy_even_without_episode(tmp_path: Path) -> None:
    kept = replace(_owned_115_file("1001", "/tv/Show {tmdb-1399}/Show.S01E03.mkv", recommended=True), sha1="A" * 40)
    copy = replace(_owned_115_file("1002", "/tv/Show {tmdb-1399}/Show (1).mkv"), sha1="A" * 40)
    service = _guard_service(tmp_path, kept, [copy])

    plan = await service.preview(CleanRequest(file_ids=(copy.file_id,), action="trash", local_action="none", task_id="scan-1"))

    assert plan.items[0].allowed is True
    assert plan.items[0].warnings == ()


@pytest.mark.asyncio
async def test_preview_still_blocks_byte_identical_file_named_as_another_episode(tmp_path: Path) -> None:
    # 文件名标的集号不同，说明有一份名字标错了：照旧拦下，让用户自己看
    kept = replace(_owned_115_file("1001", "/tv/Show {tmdb-1399}/Season 1/Show.S01E02.mkv", recommended=True), sha1="A" * 40)
    other = replace(_owned_115_file("1002", "/tv/Show {tmdb-1399}/Season 1/Show.S01E03.mkv"), sha1="A" * 40)
    service = _guard_service(tmp_path, kept, [other])

    plan = await service.preview(CleanRequest(file_ids=(other.file_id,), action="trash", local_action="none", task_id="scan-1"))

    assert plan.items[0].allowed is False
    assert plan.items[0].warnings == (_OTHER_EPISODE_WARNING,)


class _Recycle115:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool = True) -> BatchResult:
        assert to_recycle is True
        self.deleted.extend(file_ids)
        return BatchResult(total_items=len(file_ids), processed_items=len(file_ids), failed_items=0)


@pytest.mark.asyncio
async def test_stale_merged_season_group_only_cleans_versions_of_the_kept_episode(tmp_path: Path) -> None:
    """真实 IndexService + CleanExecutor：旧快照把第01、02集并成一组时，执行只删第01集的另一个版本。"""
    root = "/tv/庆余年 (2019) [tmdbid=94029]"
    kept = _owned_115_file("1001", f"{root}/庆余年 第01集.2160p.mkv", recommended=True)
    duplicate = _owned_115_file("1002", f"{root}/庆余年 第01集.1080p.mkv")
    other_episode = _owned_115_file("1003", f"{root}/庆余年 第02集.2160p.mkv")
    store = ResultIndexStore(db_path=tmp_path / "index.db")
    await store.replace_task_snapshot(
        "scan-1",
        [
            DuplicateGroup(
                group_id="merged-tmdb-94029",
                media_title="庆余年",
                media_id="tmdb:94029",
                media_type="movie",
                match_type="media_id",
                file_count=3,
                total_size=300,
                reclaimable_size=200,
                files=[kept, duplicate, other_episode],
                recommended_file_id=kept.file_id,
            )
        ],
    )
    index = IndexService(result_store=store)
    plan_store = CleanPlanStore(tmp_path / "dedup.db")
    remote = _Recycle115()
    service = CleanPlanService(
        index=index,
        resolver=FakeResolver({file.file_id: _owned_115_provenance(file.file_id) for file in (kept, duplicate, other_episode)}),
        store=plan_store,
        quarantine=object(),  # type: ignore[arg-type]
        id_factory=lambda: "plan-stale",
    )
    executor = CleanExecutor(store=plan_store, remote=remote, local=object(), index=index)  # type: ignore[arg-type]

    plan = await service.preview(CleanRequest(file_ids=(duplicate.file_id, other_episode.file_id), action="trash", local_action="none", task_id="scan-1"))
    result = await executor.execute(plan.plan_id)

    items = {item.file_id: item for item in plan.items}
    assert items[duplicate.file_id].allowed is True
    assert items[other_episode.file_id].allowed is False
    assert items[other_episode.file_id].warnings == (_OTHER_EPISODE_WARNING,)
    assert remote.deleted == [duplicate.file_id]
    assert result.status == "completed"
    assert await index.get_file("scan-1", other_episode.file_id) is not None
    assert await index.get_file("scan-1", duplicate.file_id) is None
