from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.batch_coordinator import BatchTransferCoordinator
from services.netdisk_rapid.dynamic_storage import DynamicOpenListStorageManager, TempResourceCleanupService
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import (
    DetectedShare,
    NativeProbeResult,
    OpenListInput,
    RapidUploadResult,
    SameProviderReceiveResult,
    TaskStatus,
    TemporaryResourceRecord,
)
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_capabilities import OpenListProviderCapability
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResolver
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.range_reader import PreflightDownload
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore, InMemoryNetdiskRapidStore
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadFallbackUploader, UploadSession
from services.netdisk_rapid.usecase import NetdiskRapidUsecase

pytestmark = pytest.mark.asyncio


class FakeCapabilityGateway:
    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.calls = 0

    async def require_temporary_storage(self, provider: str):
        self.calls += 1
        if self.mode == "not_configured":
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", "driver is not configured")
        if self.mode == "legacy":
            return None
        return OpenListProviderCapability(provider, True, True)


def quark_share() -> DetectedShare:
    return DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high")


def dynamic_manager(store, openlist_adapter, *, mode: str) -> DynamicOpenListStorageManager:
    return DynamicOpenListStorageManager(
        store=store,
        adapter=openlist_adapter,
        capability_gateway=FakeCapabilityGateway(mode),
        ttl_seconds=60,
    )


@pytest.fixture(autouse=True)
def _stub_source_host_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    # FakeOpenListApi 使用的 download.invalid 在部分环境会被 DNS 兜底解析到 198.18/15，
    # 从而触发 SSRF 拦截。仅把该假主机钉到公网 IP，避免集成测试依赖本机 DNS。
    import socket as _socket

    original = _socket.getaddrinfo

    def _fake_getaddrinfo(host, port=None, *args, **kwargs):
        if str(host).rstrip(".").lower() == "download.invalid":
            return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]
        return original(host, port, *args, **kwargs)

    monkeypatch.setattr("services.netdisk_rapid.range_reader.socket.getaddrinfo", _fake_getaddrinfo)


class FakeResponse:
    def __init__(self, payload: dict[str, object], status_code: int = 200, content: bytes = b"") -> None:
        self._payload = payload
        self.status_code = status_code
        self.content = content
        self.headers = {"Content-Range": "bytes 0-0/6", "Content-Length": "1"}

    def json(self) -> dict[str, object]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class FakeRangeHttp:
    def __init__(self, data: bytes = b"abcdef") -> None:
        self.data = data
        self.calls: list[dict[str, str]] = []

    def get(self, url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        request_headers = headers or {}
        self.calls.append(request_headers)
        raw_range = request_headers.get("Range", "bytes=0-0")
        start_s, end_s = raw_range.removeprefix("bytes=").split("-", 1)
        start, end = int(start_s), int(end_s)
        body = self.data[start : end + 1]
        response = FakeResponse({}, status_code=206, content=body)
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}", "Content-Length": str(len(body))}
        return response


class FakeOpenListApi:
    def __init__(self) -> None:
        self.created = 0
        self.deleted: list[str] = []

    def get_path_item(self, path: str) -> dict[str, object]:
        return {
            "name": path.rsplit("/", 1)[-1],
            "path": path,
            "size": 6,
            "is_dir": False,
            "hashinfo": "sha1:" + "A" * 40,
            "raw_url": "https://download.invalid/a",
        }

    def get_share_item(self, share_id: str, password: str | None, entry_path: str | None = None) -> dict[str, object]:
        return self.get_path_item(entry_path or "/share/a.mkv")

    def list_path(self, path: str, page: int = 1, per_page: int = 100) -> OpenListPage:
        if page == 1:
            return OpenListPage(
                (
                    self.get_path_item(f"{path}/a.mkv"),
                    {"name": "sub", "path": f"{path}/sub", "size": 0, "is_dir": True},
                ),
                page,
                per_page,
                total=3,
            )
        return OpenListPage((self.get_path_item(f"{path}/b.mkv"),), page, per_page, total=3)

    def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
        self.created += 1
        return TemporaryResourceRecord(
            "upstream-id",
            "openlist_storage",
            detected.provider,
            f"/tmp/{detected.share_id}",
            None,
            detected.share_id,
            datetime.now(UTC) + timedelta(seconds=60),
            "pending",
        )

    def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
        return self.get_path_item(f"{temporary.mount_path}/a.mkv")

    def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
        self.deleted.append(temporary.resource_id)


async def test_fake_server_discovered_quark_creates_once_and_continues() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    openlist_api = FakeOpenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.fake", token="token", api_client=openlist_api)
    gateway = FakeCapabilityGateway("ready")
    manager = DynamicOpenListStorageManager(
        store=store,
        adapter=adapter,
        capability_gateway=gateway,
        ttl_seconds=60,
    )

    lease = await manager.acquire(quark_share(), owner_id="task-1")

    assert gateway.calls == 1
    assert openlist_api.created == 1
    assert lease.source.path == "/tmp/qid/a.mkv"


async def test_fake_server_unconfigured_quark_never_creates_storage() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    openlist_api = FakeOpenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.fake", token="token", api_client=openlist_api)
    manager = dynamic_manager(store, adapter, mode="not_configured")

    with pytest.raises(NetdiskRapidError) as exc:
        await manager.acquire(quark_share(), owner_id="task-1")

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
    assert openlist_api.created == 0


async def test_fake_server_legacy_endpoint_attempts_create() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    openlist_api = FakeOpenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.fake", token="token", api_client=openlist_api)
    manager = dynamic_manager(store, adapter, mode="legacy")

    lease = await manager.acquire(quark_share(), owner_id="task-1")

    assert lease.temporary.provider == "quark_share"
    assert openlist_api.created == 1


class Fake115Http:
    def __init__(self) -> None:
        self.posts: list[tuple[str, dict[str, object], dict[str, str]]] = []
        self.responses = [
            {"status": 7, "sign_key": "k", "sign_check": "bytes=1-3"},
            {"status": 2, "reuse": True, "file_id": "target-fid"},
        ]

    def post(self, url: str, data: dict[str, object], headers: dict[str, str], content: bytes | None = None):
        self.posts.append((url, data, headers))
        return FakeResponse(self.responses.pop(0))


class EmptyNativeRegistry:
    def probe(self, detected: DetectedShare) -> NativeProbeResult:
        return NativeProbeResult(error_code="NATIVE_PROBE_UNIMPLEMENTED", error_message="not implemented")


class FakeReceiver:
    def receive(self, candidate, target_cid: str) -> SameProviderReceiveResult:
        return SameProviderReceiveResult(False, None, "SAME_PROVIDER_RECEIVE_UNAVAILABLE", "no receive")


class RecordingWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    async def enqueue_task(self, task_id: str) -> None:
        self.enqueued.append(task_id)


class FakeUploadTarget:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
        return UploadSession("up-1", None)

    async def upload_chunk(self, session: UploadSession, chunk) -> None:
        self.chunks.append(chunk.data)

    async def complete_upload(self, session: UploadSession) -> RapidUploadResult:
        return RapidUploadResult(True, "uploaded", 1, False)

    async def abort_upload(self, session: UploadSession) -> None:
        return None


class MemoryReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        return b"abcdef"[offset : offset + length]


async def test_fake_server_openlist_strict_to_115_sign_check_success() -> None:
    openlist_api = FakeOpenListApi()
    range_http = FakeRangeHttp()
    adapter = OpenListAdapter(base_url="http://openlist.fake", token="openlist-token", api_client=openlist_api, http_client=range_http)
    fallback = OpenListFallbackResolver(
        adapter=adapter,
        dynamic_manager=dynamic_manager(AsyncInMemoryNetdiskRapidStore(), adapter, mode="ready"),
    )
    target_http = Fake115Http()
    target = Pan115NormalRapidStrategy(
        cookie="UID=secret",
        http_client=target_http,
        proof_builder=ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver()),
    )
    app = NetdiskRapidUsecase(
        ShareProviderDetector(),
        EmptyNativeRegistry(),
        FakeReceiver(),
        fallback,
        adapter,
        RapidMaterialResolver(allow_hybrid_hash=False),
        {"115_normal": target, "115_open": target},
        preflight=PreflightDownload(),
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert target_http.posts[0][1]["fileid"] == "A" * 40
    assert target_http.posts[1][1]["sign_val"]
    assert "UID=secret" not in repr(target_http.posts[1][1])


async def test_fake_server_dynamic_storage_cleanup_and_batch_pagination() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    openlist_api = FakeOpenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.fake", token="token", api_client=openlist_api)
    manager = dynamic_manager(store, adapter, mode="ready")
    lease = await manager.acquire(quark_share(), owner_id="task-1")
    await manager.release(lease.temporary.resource_id, "task-1")
    await store.upsert_temp_resource(lease.temporary.__class__(**{**lease.temporary.__dict__, "expires_at": datetime.now(UTC) - timedelta(seconds=1)}))

    cleaned = await TempResourceCleanupService(store=store, adapter=adapter, batch_size=10).run_once(datetime.now(UTC))

    assert cleaned == 1
    assert openlist_api.deleted == [lease.temporary.resource_id]

    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions(batch_max_concurrency=2))
    receipt = await service.submit_openlist_directory(
        path="/movies",
        target_cid="0",
        target_type="115_normal",
        options=RapidBatchOptions(recursive=False, concurrency=2),
    )
    await BatchTransferCoordinator(store=store, task_service=service, openlist_adapter=adapter, default_per_page=2).start(receipt.batch_id)
    items = await store.list_batch_items(receipt.batch_id)
    assert len(items) == 3
    assert sum(1 for item in items if item.status is TaskStatus.SKIPPED) == 1
    assert len(worker.enqueued) == 2


async def test_fake_server_upload_fallback_reads_chunks_without_secret_leak() -> None:
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)
    target = FakeUploadTarget()

    result = await uploader.upload(UploadFallbackRequest("openlist:/a.mkv", "a.mkv", 6, "0"), MemoryReader(), target)

    assert result.success is True
    assert target.chunks == [b"abc", b"def"]
