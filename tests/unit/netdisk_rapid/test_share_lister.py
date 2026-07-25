from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, RapidShareEntry, RapidShareListing
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.share_lister import RapidShareLister

pytestmark = pytest.mark.asyncio


def _listing(*names: str) -> RapidShareListing:
    entries = tuple(RapidShareEntry(name=name, size=1, is_dir=False, ref=name) for name in names)
    return RapidShareListing(entries=entries, total=len(entries))


class FakeNativeLister:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None, str]] = []

    async def list_share_entries(self, share_id: str, receive_code: str | None, *, cid: str = "0") -> RapidShareListing:
        self.calls.append((share_id, receive_code, cid))
        return _listing("a.mkv", "b.mkv")


class FakeBridge:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def list_share_entries(self, detected: DetectedShare, *, parent_fid: str = "0") -> RapidShareListing:
        self.calls.append((detected.share_id, parent_fid))
        return _listing("q1.mkv")

    async def save_selection(self, detected: DetectedShare, *, refs: list[str], owner_id: str):
        from types import SimpleNamespace

        self.saved_refs = list(refs)
        return SimpleNamespace(
            paths=[f"/夸克网盘/sel/{ref}.mkv" for ref in refs],
            resource_id="quark-saved:selection-1",
            release=None,
        )


class FakeLevelListing:
    def __init__(self, listing: RapidShareListing) -> None:
        self.listing = listing


class FakeDynamicManager:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.acquired: list[tuple[str, str]] = []

    async def list_level(self, detected: DetectedShare, *, owner_id: str, path: str | None = None):
        self.calls.append((detected.provider, owner_id, path))
        return FakeLevelListing(_listing("d1.mkv", "sub"))

    async def acquire(self, detected: DetectedShare, *, owner_id: str):
        self.acquired.append((detected.provider, owner_id))
        return None


def build_lister() -> tuple[RapidShareLister, FakeNativeLister, FakeBridge, FakeDynamicManager]:
    native = FakeNativeLister()
    bridge = FakeBridge()
    dynamic = FakeDynamicManager()
    lister = RapidShareLister(
        detector=ShareProviderDetector(),
        native_listers={"115_share": native},
        provider_bridges={"quark_share": bridge, "uc_share": bridge},
        dynamic_manager=dynamic,
    )
    return lister, native, bridge, dynamic


async def test_lister_routes_115_to_native_inspect_client() -> None:
    lister, native, _bridge, _dynamic = build_lister()

    listing = await lister.list_share("https://115.com/s/sw115abc", "recv", cid="42")

    assert [entry.name for entry in listing.entries] == ["a.mkv", "b.mkv"]
    assert native.calls == [("sw115abc", "recv", "42")]


async def test_lister_routes_quark_to_bridge() -> None:
    lister, _native, bridge, _dynamic = build_lister()

    listing = await lister.list_share("https://pan.quark.cn/s/qid123", None)

    assert [entry.name for entry in listing.entries] == ["q1.mkv"]
    assert bridge.calls == [("qid123", "0")]


async def test_lister_routes_generic_provider_to_dynamic_manager() -> None:
    lister, _native, _bridge, dynamic = build_lister()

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
    assert lister.is_dynamic(lister.detect("https://115.com/s/sw115", None)) is False


async def test_lister_hold_mount_acquires_long_lease_for_dynamic_only() -> None:
    lister, _native, _bridge, dynamic = build_lister()

    await lister.hold_mount(lister.detect("https://www.123pan.com/s/pan123", None))
    assert dynamic.acquired == [("123_share", "selection:123_share:pan123")]

    # 非 dynamic（quark）不 acquire 挂载
    await lister.hold_mount(lister.detect("https://pan.quark.cn/s/qid", None))
    assert dynamic.acquired == [("123_share", "selection:123_share:pan123")]


class _FakeTaskService:
    def __init__(self) -> None:
        self.paths: list[str] = []
        self.owned_paths: list[tuple[str, str]] = []

    async def submit_openlist_path(self, *, path, target_cid, target_type, options):
        self.paths.append(path)
        from types import SimpleNamespace

        return SimpleNamespace(task_id=f"task-{len(self.paths)}", status="pending")

    async def submit_owned_openlist_path(self, *, path, target_cid, target_type, options, owned_temp_resource_id):
        self.paths.append(path)
        self.owned_paths.append((path, owned_temp_resource_id))
        from types import SimpleNamespace

        return SimpleNamespace(task_id=f"task-{len(self.paths)}", status="pending")


async def test_facade_submit_selection_submits_each_dynamic_path_and_holds_mount() -> None:
    from services.netdisk_rapid.facade import NetdiskRapidFacade
    from services.netdisk_rapid.options import RapidOptions

    lister, _native, _bridge, dynamic = build_lister()
    task_service = _FakeTaskService()
    facade = NetdiskRapidFacade(task_service, capability_gateway=object(), share_lister=lister)

    receipts = await facade.submit_selection(
        raw_url="https://www.123pan.com/s/pan123",
        password=None,
        refs=["/mount/a.mkv", "/mount/b.mkv"],
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(),
    )

    assert [r.task_id for r in receipts] == ["task-1", "task-2"]
    assert task_service.paths == ["/mount/a.mkv", "/mount/b.mkv"]
    # 提交前用 selection 长租约续住挂载
    assert dynamic.acquired == [("123_share", "selection:123_share:pan123")]


async def test_facade_submit_selection_quark_routes_through_bridge_save_selection() -> None:
    from services.netdisk_rapid.facade import NetdiskRapidFacade
    from services.netdisk_rapid.options import RapidOptions

    lister, _native, bridge, _dynamic = build_lister()
    task_service = _FakeTaskService()
    facade = NetdiskRapidFacade(task_service, capability_gateway=object(), share_lister=lister)

    receipts = await facade.submit_selection(
        raw_url="https://pan.quark.cn/s/qid",
        password=None,
        refs=["fid-a", "fid-b"],
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(),
    )

    # 夸克选中的 fid 经 save_selection 转存到临时挂载→拿到 OpenList 路径→逐个建 openlist_path 任务
    assert bridge.saved_refs == ["fid-a", "fid-b"]
    assert task_service.paths == ["/夸克网盘/sel/fid-a.mkv", "/夸克网盘/sel/fid-b.mkv"]
    assert task_service.owned_paths == [
        ("/夸克网盘/sel/fid-a.mkv", "quark-saved:selection-1"),
        ("/夸克网盘/sel/fid-b.mkv", "quark-saved:selection-1"),
    ]
    assert [r.task_id for r in receipts] == ["task-1", "task-2"]
