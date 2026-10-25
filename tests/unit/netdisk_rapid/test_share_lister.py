from __future__ import annotations

from contextlib import asynccontextmanager

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, RapidShareEntry, RapidShareListing
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.share_lister import RapidShareLister

pytestmark = pytest.mark.asyncio


def _listing(*names: str) -> RapidShareListing:
    entries = tuple(RapidShareEntry(name=name, size=1, is_dir=False, ref=name) for name in names)
    return RapidShareListing(entries=entries, total=len(entries))


class FakeBridge:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.selection_owner_ids: list[str] = []
        self.released_holds: list[str] = []
        self.deleted = False

    async def list_share_entries(self, detected: DetectedShare, *, parent_fid: str = "0") -> RapidShareListing:
        self.calls.append((detected.share_id, parent_fid))
        return _listing("q1.mkv")

    async def save_selection(self, detected: DetectedShare, *, refs: list[str], owner_id: str):
        from types import SimpleNamespace

        self.saved_refs = list(refs)
        self.selection_owner_ids.append(owner_id)

        async def release():
            self.deleted = True

        return SimpleNamespace(
            paths=[f"/夸克网盘/sel/{ref}.mkv" for ref in refs],
            resource_id="quark-saved:selection-1",
            release=release,
            lifecycle_version=1,
        )

    async def release_selection_hold(self, resource_id: str, lifecycle_version: int) -> None:
        self.released_holds.append(resource_id)


class FakeLevelListing:
    def __init__(self, listing: RapidShareListing) -> None:
        self.listing = listing


class FakeDynamicManager:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.acquired: list[tuple[str, str]] = []
        self.released: list[tuple[str, str]] = []

    async def list_level(self, detected: DetectedShare, *, owner_id: str, path: str | None = None):
        self.calls.append((detected.provider, owner_id, path))
        return FakeLevelListing(_listing("d1.mkv", "sub"))

    async def acquire(self, detected: DetectedShare, *, owner_id: str):
        from types import SimpleNamespace

        self.acquired.append((detected.provider, owner_id))
        return SimpleNamespace(
            temporary=SimpleNamespace(
                resource_id=f"openlist-dynamic:{detected.provider}:{detected.share_id}",
                lifecycle_version=1,
            )
        )

    async def release(self, resource_id: str, owner_id: str, lifecycle_version: int):
        self.released.append((resource_id, owner_id))


def build_lister() -> tuple[RapidShareLister, FakeBridge, FakeDynamicManager]:
    bridge = FakeBridge()
    dynamic = FakeDynamicManager()
    lister = RapidShareLister(
        detector=ShareProviderDetector(),
        provider_bridges={"quark_share": bridge, "uc_share": bridge},
        dynamic_manager=dynamic,
    )
    return lister, bridge, dynamic


async def test_lister_routes_quark_to_bridge() -> None:
    lister, bridge, _dynamic = build_lister()

    listing = await lister.list_share("https://pan.quark.cn/s/qid123", None)

    assert [entry.name for entry in listing.entries] == ["q1.mkv"]
    assert bridge.calls == [("qid123", "0")]


async def test_lister_routes_generic_provider_to_dynamic_manager() -> None:
    lister, _bridge, dynamic = build_lister()

    listing = await lister.list_share("https://www.123pan.com/s/pan123", None, cid="/mount/season1")

    assert [entry.name for entry in listing.entries] == ["d1.mkv", "sub"]
    assert dynamic.calls[0][0] == "123_share"
    assert dynamic.calls[0][2] == "/mount/season1"


async def test_lister_rejects_unsupported_provider() -> None:
    lister, *_ = build_lister()

    with pytest.raises(NetdiskRapidError) as exc:
        await lister.list_share("https://example.invalid/s/xyz", None)

    assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"


async def test_lister_is_dynamic_only_for_openlist_providers() -> None:
    lister, *_ = build_lister()

    assert lister.is_dynamic(lister.detect("https://www.123pan.com/s/pan123", None)) is True
    assert lister.is_dynamic(lister.detect("https://pan.quark.cn/s/qid", None)) is False


async def test_lister_hold_mount_acquires_long_lease_for_dynamic_only() -> None:
    lister, _bridge, dynamic = build_lister()

    await lister.hold_mount(lister.detect("https://www.123pan.com/s/pan123", None))
    assert dynamic.acquired == [("123_share", "selection:123_share:pan123")]

    # 非 dynamic（quark）不 acquire 挂载
    await lister.hold_mount(lister.detect("https://pan.quark.cn/s/qid", None))
    assert dynamic.acquired == [("123_share", "selection:123_share:pan123")]


class _FakeTaskService:
    @asynccontextmanager
    async def legacy_creation_scope(self):
        yield

    def __init__(self) -> None:
        self.paths: list[str] = []
        self.owned_paths: list[tuple[str, str]] = []
        self.managed_paths: list[tuple[str, str, str, str | None, str | None]] = []
        self.managed_directories: list[dict[str, object]] = []

    async def submit_openlist_path(self, *, path, target_cid, target_type):
        self.paths.append(path)
        from types import SimpleNamespace

        return SimpleNamespace(task_id=f"task-{len(self.paths)}", status="pending")

    async def submit_owned_openlist_path(self, *, path, target_cid, target_type, owned_temp_resource_id, source_temp_resource_version):
        self.paths.append(path)
        self.owned_paths.append((path, owned_temp_resource_id))
        from types import SimpleNamespace

        return SimpleNamespace(task_id=f"task-{len(self.paths)}", status="pending")

    async def submit_managed_openlist_path(
        self,
        *,
        path,
        target_cid,
        target_type,
        source_temp_resource_id,
        source_temp_resource_version,
        provider,
        source_share_id=None,
        source_password=None,
    ):
        self.paths.append(path)
        self.managed_paths.append((path, source_temp_resource_id, provider, source_share_id, source_password))
        from types import SimpleNamespace

        return SimpleNamespace(task_id=f"task-{len(self.paths)}", status="pending")

    async def submit_managed_openlist_directory(self, **kwargs):
        self.managed_directories.append(dict(kwargs))
        from types import SimpleNamespace

        return SimpleNamespace(batch_id="batch-1", status="pending")


async def test_facade_submit_selection_submits_each_dynamic_path_and_holds_mount() -> None:
    from services.netdisk_rapid.facade import NetdiskRapidFacade

    lister, _bridge, dynamic = build_lister()
    task_service = _FakeTaskService()
    facade = NetdiskRapidFacade(task_service, capability_gateway=object(), share_lister=lister)

    receipts = await facade.submit_selection(
        raw_url="https://www.123pan.com/s/pan123",
        password="secret-password",
        refs=["/mount/a.mkv", "/mount/b.mkv"],
        target_cid="0",
        target_type="115_normal",
    )

    assert [r.task_id for r in receipts] == ["task-1", "task-2"]
    assert task_service.paths == ["/mount/a.mkv", "/mount/b.mkv"]
    assert task_service.managed_paths == [
        ("/mount/a.mkv", "openlist-dynamic:123_share:pan123", "123_share", "pan123", "secret-password"),
        ("/mount/b.mkv", "openlist-dynamic:123_share:pan123", "123_share", "pan123", "secret-password"),
    ]
    # 提交时由 task owner 接管资源，随后释放 selection owner。
    assert dynamic.acquired == [("123_share", "selection:123_share:pan123")]
    assert dynamic.released == [("openlist-dynamic:123_share:pan123", "selection:123_share:pan123")]


async def test_facade_submit_dynamic_directory_transfers_mount_to_batch_owner() -> None:
    from services.netdisk_rapid.facade import NetdiskRapidFacade
    from services.netdisk_rapid.options import RapidBatchOptions

    lister, _bridge, dynamic = build_lister()
    task_service = _FakeTaskService()
    facade = NetdiskRapidFacade(task_service, capability_gateway=object(), share_lister=lister)
    options = RapidBatchOptions(recursive=True)

    receipt = await facade.submit_dynamic_directory(
        raw_url="https://www.guangyapan.com/s/gy123",
        password="secret-password",
        path="/mount/Season",
        target_cid="0",
        target_type="115_normal",
        options=options,
    )

    assert receipt.batch_id == "batch-1"
    assert task_service.managed_directories == [
        {
            "path": "/mount/Season",
            "target_cid": "0",
            "target_type": "115_normal",
            "options": options,
            "provider": "guangya_share",
            "source_temp_resource_id": "openlist-dynamic:guangya_share:gy123",
            "source_temp_resource_version": 1,
        }
    ]
    assert dynamic.acquired == [("guangya_share", "selection:guangya_share:gy123")]
    assert dynamic.released == [("openlist-dynamic:guangya_share:gy123", "selection:guangya_share:gy123")]


async def test_facade_submit_selection_quark_routes_through_bridge_save_selection() -> None:
    from services.netdisk_rapid.facade import NetdiskRapidFacade

    lister, bridge, _dynamic = build_lister()
    task_service = _FakeTaskService()
    facade = NetdiskRapidFacade(task_service, capability_gateway=object(), share_lister=lister)

    receipts = await facade.submit_selection(
        raw_url="https://pan.quark.cn/s/qid",
        password=None,
        refs=["fid-a", "fid-b"],
        target_cid="0",
        target_type="115_normal",
    )

    # 夸克选中的 fid 经 save_selection 转存到临时挂载→拿到 OpenList 路径→逐个建 openlist_path 任务
    assert bridge.saved_refs == ["fid-a", "fid-b"]
    assert task_service.paths == ["/夸克网盘/sel/fid-a.mkv", "/夸克网盘/sel/fid-b.mkv"]
    assert task_service.owned_paths == [
        ("/夸克网盘/sel/fid-a.mkv", "quark-saved:selection-1"),
        ("/夸克网盘/sel/fid-b.mkv", "quark-saved:selection-1"),
    ]
    assert bridge.released_holds == ["quark-saved:selection-1"]
    assert bridge.deleted is False
    assert [r.task_id for r in receipts] == ["task-1", "task-2"]


async def test_facade_repeated_quark_selection_uses_distinct_bridge_owner_ids() -> None:
    from services.netdisk_rapid.facade import NetdiskRapidFacade

    lister, bridge, _dynamic = build_lister()
    facade = NetdiskRapidFacade(_FakeTaskService(), capability_gateway=object(), share_lister=lister)

    for _ in range(2):
        await facade.submit_selection(
            raw_url="https://pan.quark.cn/s/qid",
            password=None,
            refs=["fid-a"],
            target_cid="0",
            target_type="115_normal",
        )

    assert len(bridge.selection_owner_ids) == 2
    assert all(owner_id.startswith("selection:") for owner_id in bridge.selection_owner_ids)
    assert len(set(bridge.selection_owner_ids)) == 2
