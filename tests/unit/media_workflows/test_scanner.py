import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from tests.media_workflows_fake_drive import FakeDrive


def entry(file_id, parent="0", *, binding="a", is_dir=False):
    return CloudEntry(binding, file_id, parent, f"{file_id}{'' if is_dir else '.mkv'}", is_dir, 0 if is_dir else 20, None, None, None)


async def make_scan(tmp_path):
    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    for binding in ("a", "b"):
        await db.execute("INSERT INTO mw_bindings VALUES (?,'pan115',?, 'fixture',1,'verified',1,1)", (binding, f"identity:{binding}"))
    jobs = JobStore(db, clock=lambda: 1000)
    return path, db, jobs


async def claim_scan(jobs, key, binding="a"):
    receipt = await jobs.create(
        JobCommand(
            "library.scan",
            f"{binding}:0",
            key,
            {"binding_id": binding, "root_id": "0", "recursive": True},
            1,
            "library:default",
            CommandContext("admin:test", "admin_api", key, "trace:test", "native:test"),
        )
    )
    return await jobs.claim("worker", 1000, 10000), receipt


@pytest.mark.asyncio
async def test_scan_resumes_on_disk_with_cursor_and_preserves_frozen_metadata(tmp_path):
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    path, db, jobs = await make_scan(tmp_path)
    drive = FakeDrive()
    drive.add(entry("0", is_dir=True))
    drive.pages["a", "0", None] = DirectoryPage((entry("1"),), "page-2", False)
    drive.pages["a", "0", "page-2"] = RuntimeError("worker stopped abruptly")
    claim, _ = await claim_scan(jobs, "scan-a")
    with pytest.raises(RuntimeError):
        await Scanner(LibraryStore(db, jobs), drive).run(claim, "a", "0", True)
    await db.close()

    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 1000)
    store = LibraryStore(db, jobs)
    drive.pages["a", "0", "page-2"] = DirectoryPage((entry("2", is_dir=True),), "page-3", False)
    drive.pages["a", "0", "page-3"] = DirectoryPage((entry("3"),), None, True)
    drive.add(entry("4", "2"))
    try:
        snapshot_id = await Scanner(store, drive).run(claim, "a", "0", True)
        view = await store.get_snapshot(snapshot_id)
        assert view["state"] == "complete" and view["discovered_files"] == 3 and view["discovered_dirs"] == 1
        page = await store.list_files(snapshot_id, limit=2)
        assert [item["file_id"] for item in page["items"]] == ["1", "2"]
        assert [item["relative_path"] for item in (await store.list_files(snapshot_id, cursor=page["next_cursor"]))["items"]] == ["3.mkv", "2/4.mkv"]
        assert drive.calls.count(("list", "a", "0", None)) == 1
        assert await Scanner(store, drive).run(claim, "a", "0", True) == snapshot_id
        assert await store.get_snapshot(snapshot_id) == view
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_limited_scan_restarts_once_retry_after_expires(tmp_path):
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    _, db, jobs = await make_scan(tmp_path)
    now = [1000]
    jobs.clock = lambda: now[0]
    drive = FakeDrive()
    drive.pages["a", "0", None] = MediaWorkflowError("PROVIDER_RATE_LIMITED", "读目录受限", retryable=True, details={"retry_at_ms": 46000})
    claim, receipt = await claim_scan(jobs, "rate")
    await jobs.release_after_stop(claim)
    registry = JobRegistry()
    store = LibraryStore(db, jobs)
    registry.register("library.scan", Scanner(store, drive).handle)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=10000, heartbeat_ms=1000)
    try:
        assert await runner.run_once()
        waiting = await jobs.get(receipt.job_id)
        assert waiting["state"] == "waiting_retry" and waiting["error"]["code"] == "PROVIDER_RATE_LIMITED"
        assert (await store.get_snapshot(waiting["result"]["snapshot_id"]))["state"] == "incomplete"
        now[0] = 45999
        assert not await runner.run_once()
        now[0] = 46000
        del drive.pages["a", "0", None]
        assert await runner.run_once()
        done = await jobs.get(receipt.job_id)
        assert done["state"] == "succeeded" and done["attempt_no"] == 2
        assert done["attempts"][0]["outcome"] == "failed" and done["attempts"][1]["outcome"] == "succeeded"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_failed_scan_retains_evidence_without_fabricating_complete_snapshot(tmp_path):
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    _, db, jobs = await make_scan(tmp_path)
    drive = FakeDrive()
    drive.add(entry("0", is_dir=True))
    drive.pages["a", "0", None] = DirectoryPage((entry("1"),), "next", False)
    drive.pages["a", "0", "next"] = MediaWorkflowError("PROVIDER_RATE_LIMITED", "limited", retryable=True)
    # An exhausted read retry budget must keep its partial evidence.
    await db.execute("UPDATE mw_config_versions SET payload_json=json_set(payload_json,'$.retry_max_attempts',1)")
    claim, receipt = await claim_scan(jobs, "scan-error")
    await jobs.release_after_stop(claim)
    store = LibraryStore(db, jobs)
    registry = JobRegistry()
    registry.register("library.scan", Scanner(store, drive).handle)
    try:
        assert await JobRunner(jobs, registry, worker_id="next", lease_ms=10000, heartbeat_ms=1000).run_once()
        result = await jobs.get(receipt.job_id)
        assert result["state"] == "failed"
        snapshot = await store.get_snapshot(result["result"]["snapshot_id"])
        assert snapshot["state"] == "incomplete"
        assert snapshot["failed_directories"] == [{"parent_id": "0", "code": "PROVIDER_RATE_LIMITED"}]
        assert snapshot["discovered_files"] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_duplicate_offset_page_restarts_only_affected_directory(tmp_path):
    from collections import deque

    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    class ChangingDrive(FakeDrive):
        first = deque(
            (
                DirectoryPage((entry("11", "5"),), "second", False),
                DirectoryPage((entry("11", "5"), entry("12", "5")), None, True),
            )
        )

        async def list_page(self, binding_id, parent_id, cursor, page_size):
            if parent_id == "5" and cursor is None:
                self.calls.append(("list", binding_id, parent_id, cursor))
                return self.first.popleft()
            return await super().list_page(binding_id, parent_id, cursor, page_size)

    _, db, jobs = await make_scan(tmp_path)
    drive = ChangingDrive()
    drive.add(entry("0", is_dir=True))
    drive.add(entry("5", is_dir=True))
    drive.pages["a", "5", "second"] = DirectoryPage((entry("11", "5"),), None, True)
    store = LibraryStore(db, jobs)
    try:
        claim, _ = await claim_scan(jobs, "duplicate")
        snapshot_id = await Scanner(store, drive).run(claim, "a", "0", True)
        snapshot = await store.get_snapshot(snapshot_id)
        assert snapshot["complete"]
        assert snapshot["unstable_directory_count"] == 1
        assert snapshot["discovered_files"] == 2
        assert drive.calls.count(("list", "a", "0", None)) == 1
        assert drive.calls.count(("list", "a", "5", None)) == 2
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_cancellation_and_nonrecursive_scopes_never_infer_missing_entries(tmp_path):
    import asyncio

    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore, scan_snapshot_id

    reading, ready = asyncio.Event(), asyncio.Event()

    class CancelDrive(FakeDrive):
        async def list_page(self, binding_id, parent_id, cursor, page_size):
            if cursor is not None:
                reading.set()
                await ready.wait()
            return await super().list_page(binding_id, parent_id, cursor, page_size)

    _, db, jobs = await make_scan(tmp_path)
    drive = CancelDrive()
    drive.add(entry("0", is_dir=True))
    drive.pages["a", "0", None] = DirectoryPage((entry("1"),), "second", False)
    drive.pages["a", "0", "second"] = DirectoryPage((entry("2"),), None, True)
    store = LibraryStore(db, jobs)
    try:
        claim, receipt = await claim_scan(jobs, "cancel")
        task = asyncio.create_task(Scanner(store, drive).run(claim, "a", "0", False))
        await asyncio.wait_for(reading.wait(), 2)
        job = await jobs.get(receipt.job_id)
        await jobs.cancel(receipt.job_id, job["revision"])
        ready.set()
        with pytest.raises(MediaWorkflowError) as err:
            await asyncio.wait_for(task, 2)
        assert err.value.code == "LEASE_LOST"
        view = await store.get_snapshot(scan_snapshot_id(claim))
        assert view["state"] == "cancelled" and view["discovered_files"] == 1
        assert view["scope"] == {"root_id": "0", "recursive": False, "filters": {}, "rules_version": 1}
        assert not view["complete"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_same_file_id_in_two_bindings_has_independent_frozen_facts(tmp_path):
    from dataclasses import replace

    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    _, db, jobs = await make_scan(tmp_path)
    drive = FakeDrive()
    for binding in ("a", "b"):
        drive.add(entry("0", binding=binding, is_dir=True))
        drive.add(replace(entry("1", binding=binding), name=f"{binding}.mkv"))
    store = LibraryStore(db, jobs)
    scanner = Scanner(store, drive)
    try:
        snapshots = []
        for binding in ("a", "b"):
            claim, _ = await claim_scan(jobs, f"scan-{binding}", binding=binding)
            snapshots.append(await scanner.run(claim, binding, "0", False))
            await jobs.finish(claim, "succeeded", {"snapshot_id": snapshots[-1]})
        assert [(await store.list_files(snapshot))["items"][0]["name"] for snapshot in snapshots] == ["a.mkv", "b.mkv"]
        assert [tuple(row) for row in await db.fetchall("SELECT binding_id,file_id FROM mw_cloud_files ORDER BY binding_id")] == [("a", "1"), ("b", "1")]
    finally:
        await db.close()


def folder(file_id, parent, name):
    return CloudEntry("a", file_id, parent, name, True, 0, None, None, None)


@pytest.mark.asyncio
async def test_filtered_scan_reads_only_the_selected_folders_and_the_way_to_them(tmp_path):
    from services.media_workflows.library.scan_scope import ScanFilter
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    _, db, jobs = await make_scan(tmp_path)
    drive = FakeDrive()
    drive.add(entry("0", is_dir=True))
    for item in (
        folder("show", "0", "Show (2024)"),
        folder("season", "show", "Season 1"),
        entry("e1", "season"),
        folder("other", "0", "Other (2020)"),
        entry("o1", "other"),
        folder("drama", "0", "国产剧"),
        folder("listed", "drama", "Show (2024)"),
        entry("l1", "listed"),
        folder("elsewhere", "drama", "Elsewhere"),
        folder("archive", "0", "Archive"),
        folder("year", "archive", "2019"),
        folder("kept", "year", "剧集X"),
        entry("k1", "kept"),
        folder("old", "archive", "Old"),
        entry("loose"),
    ):
        drive.add(item)
    scope = ScanFilter(frozenset({"kept"}), frozenset({"archive", "year"}), frozenset({("国产剧", "show (2024)")}), frozenset({"show"}), 99)
    claim, _ = await claim_scan(jobs, "filtered")
    store = LibraryStore(db, jobs)
    try:
        snapshot_id = await Scanner(store, drive).run(claim, "a", "0", False, scope.as_filters())
        view = await store.get_snapshot(snapshot_id)
        assert view["complete"] and view["scope"] == {"root_id": "0", "recursive": False, "filters": scope.as_filters(), "rules_version": 1}
        assert {call[2] for call in drive.calls if call[0] == "list"} == {"0", "show", "season", "drama", "listed", "archive", "year", "kept"}
        files = {item["relative_path"] for item in (await store.list_files(snapshot_id, is_dir=False, limit=200))["items"]}
        assert files == {"loose.mkv", "Show (2024)/Season 1/e1.mkv", "国产剧/Show (2024)/l1.mkv", "Archive/2019/剧集X/k1.mkv"}
        # Resuming the same scan with another selection is refused instead of mixing two scopes in one snapshot.
        with pytest.raises(MediaWorkflowError) as err:
            await Scanner(store, drive).run(claim, "a", "0", False, ScanFilter(frozenset(), frozenset(), frozenset(), frozenset({"other"}), 5).as_filters())
        assert err.value.code == "SCAN_SCOPE_MISMATCH"
    finally:
        await db.close()


@pytest.mark.parametrize(
    ("name", "related"),
    [
        ("Show (2024)", True),
        ("Show.S01.1080p.WEB-DL", True),
        ("[字幕组] Show [01-12]", True),
        ("【合集】Show 第一季", True),
        ("Show (2024) {tmdb-99}", True),
        ("Anything {tmdb-99}", True),
        ("Show (2024) {tmdb-5}", False),
        ("The Show", False),
        ("Other (2020)", False),
        ("国产剧", False),
        ("Season 1", False),
    ],
)
def test_a_folder_belongs_to_the_subscription_by_its_tmdb_tag_or_leading_title(name, related):
    from services.media_workflows.library.scan_scope import ScanFilter

    assert ScanFilter(frozenset(), frozenset(), frozenset(), frozenset({"show"}), 99).related(name) is related


def test_a_one_character_title_only_selects_a_folder_with_exactly_that_name():
    from services.media_workflows.library.scan_scope import ScanFilter

    scope = ScanFilter(frozenset(), frozenset(), frozenset(), frozenset({"她"}), 7)
    assert scope.related("她") and not scope.related("她们 (2020)")


def test_scan_filters_are_validated_and_normalized():
    from services.media_workflows.library.scan_scope import ScanFilter

    assert ScanFilter.parse({}) is None
    parsed = ScanFilter.parse({"directories": ["b", "a"], "via": [], "paths": [["X", "Y"]], "titles": ["show"], "tmdb_id": 9})
    assert parsed.as_filters() == {"directories": ["a", "b"], "via": [], "paths": [["x", "y"]], "titles": ["show"], "tmdb_id": 9}
    for invalid in ({"directories": "a"}, {"directories": [], "via": [], "paths": [[]], "titles": [], "tmdb_id": 1}, {"unknown": 1}):
        with pytest.raises(MediaWorkflowError) as err:
            ScanFilter.parse(invalid)
        assert err.value.code == "VALIDATION_ERROR"
