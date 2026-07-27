from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI

from services.netdisk_rapid import runtime_factory as runtime_factory_module
from services.netdisk_rapid.batch_coordinator import BatchTransferCoordinator
from services.netdisk_rapid.dynamic_storage import DynamicOpenListStorageManager, TempResourceCleanupService
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    DetectedShare,
    TaskStatus,
    TemporaryResourceRecord,
    TransferMode,
)
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_capabilities import OpenListProviderCapability
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.worker import WorkerTaskContext
from tests.integration.netdisk_rapid_powerlist_fake_support import (
    POWERLIST_OPENLIST_TOKEN,
    POWERLIST_RUNTIME_CASES,
    PowerListRuntimeCase,
    PowerListRuntimeFakeServer,
)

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
        if str(host).rstrip(".").lower() in {"download.invalid", "openlist.fake"}:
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


class RuntimeOpenListTransferFakeServer:
    base_url = "https://openlist.fake"
    quark_share_url = "https://pan.quark.cn/s/move-share"
    readonly_share_url = "https://www.123pan.com/s/copy-share"
    file_name = "Movie.mkv"
    file_size = 2_111_126_885

    def __init__(self) -> None:
        self.move_submissions = 0
        self.copy_submissions = 0
        self.source_body_ranges: list[str] = []
        self.rapid_upload_calls = 0
        self.move_info_calls = 0
        self.copy_info_calls = 0
        self.move_cancel_calls = 0
        self.move_retry_calls = 0
        self.saved_folder_name: str | None = None
        self.source_exists = False
        self.dynamic_mount_path: str | None = None
        self.dynamic_storage_exists = False
        self.dynamic_storage_deleted = False
        self.target_exists = False

    @property
    def source_path(self) -> str:
        if self.saved_folder_name is None:
            raise AssertionError("temporary source folder has not been created")
        return f"/夸克网盘/{self.saved_folder_name}/{self.file_name}"

    @property
    def readonly_source_path(self) -> str:
        if self.dynamic_mount_path is None:
            raise AssertionError("readonly source mount has not been created")
        return f"{self.dynamic_mount_path}/{self.file_name}"

    async def get(self, url: str, **kwargs) -> FakeResponse:
        parsed = urlparse(url)
        path = parsed.path
        if parsed.netloc == "openlist.fake" and path == "/api/admin/storage/capabilities":
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "version": 1,
                        "providers": [
                            {
                                "provider": "quark_share",
                                "configured": True,
                                "temporary_storage": True,
                            },
                            {
                                "provider": "123_share",
                                "configured": True,
                                "temporary_storage": True,
                            },
                        ],
                    },
                }
            )
        if parsed.netloc == "openlist.fake" and path == "/api/admin/storage/list":
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "content": [
                            {"id": 1, "driver": "Quark", "mount_path": "/夸克网盘", "status": "work"},
                            {"id": 2, "driver": "115 Open", "mount_path": "/115网盘", "status": "work"},
                        ]
                    },
                }
            )
        if parsed.netloc == "openlist.fake" and path == "/api/admin/storage/get":
            assert parse_qs(parsed.query) == {"id": ["1"]}
            return FakeResponse({"code": 200, "data": {"id": 1, "addition": json.dumps({"cookie": "fixture-cookie"})}})
        if parsed.netloc == "openlist.fake" and path == "/raw/Movie.mkv":
            raw_range = str((kwargs.get("headers") or {}).get("Range") or "")
            assert raw_range.startswith("bytes=")
            start_s, end_s = raw_range.removeprefix("bytes=").split("-", 1)
            start, end = int(start_s), int(end_s)
            assert 0 <= start <= end < self.file_size
            assert end - start + 1 <= 128 * 1024
            self.source_body_ranges.append(raw_range)
            content = b"x" * (end - start + 1)
            response = FakeResponse({}, status_code=206, content=content)
            response.headers = {
                "Content-Range": f"bytes {start}-{end}/{self.file_size}",
                "Content-Length": str(len(content)),
            }
            return response
        if parsed.netloc == "drive-pc.quark.cn" and path.endswith("/share/sharepage/detail"):
            return FakeResponse(
                {
                    "status": 200,
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "fid": "source-file",
                                "pdir_fid": "0",
                                "file_name": self.file_name,
                                "size": self.file_size,
                                "dir": False,
                                "share_fid_token": "source-token",
                            }
                        ]
                    },
                }
            )
        raise AssertionError(f"unexpected fake GET: {parsed.netloc}{path}")

    async def post(self, url: str, **kwargs) -> FakeResponse:
        parsed = urlparse(url)
        path = parsed.path
        if parsed.netloc == "uplb.115.com":
            self.rapid_upload_calls += 1
            return FakeResponse({"status": 0})
        if parsed.netloc == "drive-pc.quark.cn":
            return self._post_quark(path, kwargs)
        if parsed.netloc == "openlist.fake":
            return self._post_openlist(path, kwargs)
        raise AssertionError(f"unexpected fake POST: {parsed.netloc}{path}")

    def _post_quark(self, path: str, kwargs) -> FakeResponse:
        if path.endswith("/share/sharepage/token"):
            return FakeResponse({"status": 200, "code": 0, "data": {"stoken": "share-token"}})
        if path.endswith("/file"):
            self.saved_folder_name = str(kwargs["json"]["file_name"])
            return FakeResponse({"status": 200, "code": 0, "data": {"fid": "temp-folder"}})
        if path.endswith("/share/sharepage/save"):
            self.source_exists = True
            return FakeResponse({"status": 200, "code": 0, "data": {"task_id": "quark-save-1"}})
        if path.endswith("/file/delete"):
            self.source_exists = False
            return FakeResponse({"status": 200, "code": 0, "data": {}})
        raise AssertionError(f"unexpected fake Quark POST: {path}")

    def _post_openlist(self, path: str, kwargs) -> FakeResponse:
        if path == "/api/admin/storage/create":
            payload = kwargs["json"]
            assert payload["driver"] == "123PanShare"
            assert payload["web_proxy"] is True
            self.dynamic_mount_path = str(payload["mount_path"])
            self.dynamic_storage_exists = True
            self.dynamic_storage_deleted = False
            return FakeResponse({"code": 200, "data": {"id": 3}})
        if path == "/api/admin/storage/delete":
            assert kwargs["params"] == {"id": "3"}
            self.dynamic_storage_exists = False
            self.dynamic_storage_deleted = True
            return FakeResponse({"code": 200, "data": {}})
        if path == "/api/fs/list":
            payload = kwargs["json"]
            if self.dynamic_storage_exists and payload["path"] == self.dynamic_mount_path:
                return FakeResponse(
                    {
                        "code": 200,
                        "data": {
                            "content": [
                                {
                                    "name": self.file_name,
                                    "path": self.readonly_source_path,
                                    "size": self.file_size,
                                    "is_dir": False,
                                }
                            ],
                            "total": 1,
                        },
                    }
                )
            return FakeResponse({"code": 200, "data": {"content": [], "total": 0}})
        if path == "/api/fs/get":
            return self._openlist_get(str(kwargs["json"]["path"]))
        if path == "/api/fs/copy":
            self.copy_submissions += 1
            payload = kwargs["json"]
            assert payload == {
                "src_dir": self.readonly_source_path.rsplit("/", 1)[0],
                "dst_dir": "/115网盘",
                "names": [self.file_name],
                "overwrite": False,
                "skip_existing": False,
            }
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "tasks": [
                            {
                                "id": "copy-1",
                                "state": "pending",
                                "status": "pending",
                                "progress": 0,
                                "total_bytes": self.file_size,
                            }
                        ]
                    },
                }
            )
        if path == "/api/fs/move":
            self.move_submissions += 1
            payload = kwargs["json"]
            assert payload == {
                "src_dir": self.source_path.rsplit("/", 1)[0],
                "dst_dir": "/115网盘",
                "names": [self.file_name],
                "overwrite": False,
                "skip_existing": False,
            }
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "tasks": [
                            {
                                "id": "move-1",
                                "state": "pending",
                                "status": "pending",
                                "progress": 0,
                                "total_bytes": self.file_size,
                            }
                        ]
                    },
                }
            )
        if path.startswith("/api/task/"):
            return self._post_openlist_task(path, kwargs)
        raise AssertionError(f"unexpected fake OpenList POST: {path}")

    def _post_openlist_task(self, path: str, kwargs) -> FakeResponse:
        if path == "/api/task/copy/info":
            assert kwargs["params"] == {"tid": "copy-1"}
            self.copy_info_calls += 1
            if self.copy_info_calls == 1:
                state = "running"
                progress = 50
            else:
                state = "succeeded"
                progress = 100
                self.target_exists = True
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "task": {
                            "id": "copy-1",
                            "state": state,
                            "status": state,
                            "progress": progress,
                            "total_bytes": self.file_size,
                        }
                    },
                }
            )
        if path == "/api/task/move/info":
            assert kwargs["params"] == {"tid": "move-1"}
            self.move_info_calls += 1
            if self.move_info_calls == 1:
                state = "running"
                progress = 50
            else:
                state = "succeeded"
                progress = 100
                self.source_exists = False
                self.target_exists = True
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "task": {
                            "id": "move-1",
                            "state": state,
                            "status": state,
                            "progress": progress,
                            "total_bytes": self.file_size,
                        }
                    },
                }
            )
        if path == "/api/task/move/cancel":
            assert kwargs["params"] == {"tid": "move-1"}
            self.move_cancel_calls += 1
            return FakeResponse({"code": 200, "data": {}})
        if path == "/api/task/move/retry":
            assert kwargs["params"] == {"tid": "move-1"}
            self.move_retry_calls += 1
            return FakeResponse({"code": 200, "data": {}})
        raise AssertionError(f"unexpected fake OpenList task POST: {path}")

    def _openlist_get(self, path: str) -> FakeResponse:
        if path == "/115网盘":
            return FakeResponse({"code": 200, "data": {"path": path, "name": "115网盘", "size": 0, "is_dir": True}})
        if self.saved_folder_name is not None and path == self.source_path and self.source_exists:
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "path": path,
                        "name": self.file_name,
                        "size": self.file_size,
                        "is_dir": False,
                        "hashinfo": "sha1:" + "A" * 40,
                        "raw_url": f"{self.base_url}/raw/{self.file_name}",
                    },
                }
            )
        if self.dynamic_storage_exists and path == self.readonly_source_path:
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "path": path,
                        "name": self.file_name,
                        "size": self.file_size,
                        "is_dir": False,
                        "raw_url": f"{self.base_url}/raw/{self.file_name}",
                    },
                }
            )
        target_path = f"/115网盘/{self.file_name}"
        if path == target_path and self.target_exists:
            return FakeResponse({"code": 200, "data": {"path": path, "name": self.file_name, "size": self.file_size, "is_dir": False}})
        return FakeResponse({"code": 500, "message": "object not found"})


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


class RecordingWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    async def enqueue_task(self, task_id: str) -> None:
        self.enqueued.append(task_id)


async def test_fake_server_dynamic_storage_cleanup_and_batch_pagination() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    openlist_api = FakeOpenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.fake", token="token", api_client=openlist_api)
    manager = dynamic_manager(store, adapter, mode="ready")
    lease = await manager.acquire(quark_share(), owner_id="task-1")
    await manager.release(lease.temporary.resource_id, "task-1", lease.temporary.lifecycle_version)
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


async def test_real_runtime_rejects_115_share_url_as_source(monkeypatch: pytest.MonkeyPatch) -> None:
    """115 已完全移出秒传来源：真实 facade + 真实检测器下提交 115 链接必须被拒。

    契约层用的是 FakeFacade（任何 URL 都收），证明不了真实判定；这里走完整运行时接线。
    """
    fake_server = RuntimeOpenListTransferFakeServer()

    async def get_fake_http_client():
        return fake_server

    monkeypatch.setattr(runtime_factory_module, "get_http_client", get_fake_http_client)

    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL=fake_server.base_url,
        NETDISK_RAPID_OPENLIST_TOKEN="fixture-token",
        NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS=3600,
        NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=3600,
        CLOUD115_COOKIE="UID=fixture",
        CLOUD115_OPEN_ACCESS_TOKEN=None,
        CLOUD115_OPEN_REFRESH_TOKEN=None,
        WEBSOCKET_ENABLED=False,
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=AsyncInMemoryNetdiskRapidStore())
    app = FastAPI()
    runtime = await factory.startup(app)
    assert runtime is not None

    try:
        for raw_url in ("https://115.com/s/swn123", "https://115cdn.com/s/swn123"):
            receipt = await runtime.facade.submit_share(
                raw_url=raw_url,
                password="abcd",
                target_cid="0",
                target_type="115_normal",
            )
            await runtime.worker.join()

            task = await runtime.store.get_task(receipt.task_id)
            assert task is not None
            assert task.status is TaskStatus.FAILED
            assert task.error_code == "SOURCE_UNSUPPORTED_PROVIDER"
            # 关键：115 来源在任何阶段都不得触发 115 同盘接收或真实传输。
            assert fake_server.source_body_ranges == []
            assert fake_server.rapid_upload_calls == 0
            assert fake_server.move_submissions == 0
            assert fake_server.copy_submissions == 0
    finally:
        await factory.shutdown(app)


async def test_owned_quark_source_attempts_metadata_rapid_then_moves_once_without_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_server = RuntimeOpenListTransferFakeServer()

    async def get_fake_http_client():
        return fake_server

    monkeypatch.setattr(runtime_factory_module, "get_http_client", get_fake_http_client)

    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL=fake_server.base_url,
        NETDISK_RAPID_OPENLIST_TOKEN="fixture-token",
        NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS=3600,
        NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=3600,
        CLOUD115_COOKIE="UID=fixture",
        CLOUD115_OPEN_ACCESS_TOKEN=None,
        CLOUD115_OPEN_REFRESH_TOKEN=None,
        WEBSOCKET_ENABLED=False,
    )
    store = AsyncInMemoryNetdiskRapidStore()
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=store)
    app = FastAPI()
    runtime = await factory.startup(app)
    assert runtime is not None
    runtime.worker.usecase.ingest_executor.transfer_executor._poll_interval = 0

    try:
        receipt = await runtime.facade.submit_share(
            raw_url=fake_server.quark_share_url,
            password=None,
            target_cid="0",
            target_type="115_normal",
        )
        await runtime.worker.join()

        task = await runtime.store.get_task(receipt.task_id)
        assert task is not None
        assert fake_server.move_submissions == 1
        assert fake_server.copy_submissions == 0
        assert task.error_code is None
        assert task.status is TaskStatus.SUCCESS
        assert task.transfer_mode is TransferMode.OPENLIST_MOVE
        assert fake_server.source_body_ranges == ["bytes=0-131071"]
        assert fake_server.rapid_upload_calls == 1
        assert fake_server.target_exists is True
        assert fake_server.source_exists is False
    finally:
        await factory.shutdown(app)


async def test_readonly_123_source_without_sha1_copies_once_without_body_read_and_removes_mount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_server = RuntimeOpenListTransferFakeServer()

    async def get_fake_http_client():
        return fake_server

    monkeypatch.setattr(runtime_factory_module, "get_http_client", get_fake_http_client)

    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL=fake_server.base_url,
        NETDISK_RAPID_OPENLIST_TOKEN="fixture-token",
        NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS=3600,
        NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=3600,
        CLOUD115_COOKIE="UID=fixture",
        CLOUD115_OPEN_ACCESS_TOKEN=None,
        CLOUD115_OPEN_REFRESH_TOKEN=None,
        WEBSOCKET_ENABLED=False,
    )
    store = AsyncInMemoryNetdiskRapidStore()
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=store)
    app = FastAPI()
    runtime = await factory.startup(app)
    assert runtime is not None
    runtime.worker.usecase.ingest_executor.transfer_executor._poll_interval = 0

    try:
        receipt = await runtime.facade.submit_share(
            raw_url=fake_server.readonly_share_url,
            password=None,
            target_cid="0",
            target_type="115_normal",
        )
        await runtime.worker.join()

        task = await runtime.store.get_task(receipt.task_id)
        attempts = await runtime.store.list_attempts(receipt.task_id)
        assert task is not None
        assert task.error_code is None
        assert task.status is TaskStatus.SUCCESS
        assert task.transfer_mode is TransferMode.OPENLIST_COPY
        assert fake_server.copy_submissions == 1
        assert fake_server.move_submissions == 0
        assert fake_server.source_body_ranges == []
        assert fake_server.rapid_upload_calls == 0
        assert fake_server.target_exists is True
        assert fake_server.dynamic_storage_deleted is True
        assert [attempt.phase for attempt in attempts] == [
            "submit",
            "source_metadata_bridge",
            "openlist_transfer",
        ]
        assert attempts[1].error_code == "SOURCE_HASH_UNAVAILABLE"
    finally:
        await factory.shutdown(app)


def _runtime_settings(
    fake_server: RuntimeOpenListTransferFakeServer | PowerListRuntimeFakeServer,
    *,
    token: str = "fixture-token",
) -> SimpleNamespace:
    return SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL=fake_server.base_url,
        NETDISK_RAPID_OPENLIST_TOKEN=token,
        NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS=3600,
        NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=3600,
        CLOUD115_COOKIE="UID=fixture",
        CLOUD115_OPEN_ACCESS_TOKEN=None,
        CLOUD115_OPEN_REFRESH_TOKEN=None,
        WEBSOCKET_ENABLED=False,
    )


def _install_runtime_fake(
    monkeypatch: pytest.MonkeyPatch,
    fake_server: RuntimeOpenListTransferFakeServer | PowerListRuntimeFakeServer,
) -> None:
    async def get_fake_http_client():
        return fake_server

    monkeypatch.setattr(runtime_factory_module, "get_http_client", get_fake_http_client)


async def _start_runtime(
    monkeypatch: pytest.MonkeyPatch,
    fake_server: RuntimeOpenListTransferFakeServer | PowerListRuntimeFakeServer,
    *,
    token: str = "fixture-token",
):
    _install_runtime_fake(monkeypatch, fake_server)
    factory = NetdiskRapidRuntimeFactory(
        settings=_runtime_settings(fake_server, token=token),
        store=AsyncInMemoryNetdiskRapidStore(),
    )
    app = FastAPI()
    runtime = await factory.startup(app)
    assert runtime is not None
    runtime.worker.usecase.ingest_executor.transfer_executor._poll_interval = 0
    return factory, app, runtime


def _assert_request_trace_is_safe(
    fake_server: PowerListRuntimeFakeServer,
    caplog: pytest.LogCaptureFixture,
    cases: tuple[PowerListRuntimeCase, ...],
) -> None:
    observed = json.dumps(fake_server.request_trace, ensure_ascii=False) + caplog.text
    assert POWERLIST_OPENLIST_TOKEN not in observed
    assert "bearer" not in observed.lower()
    assert "authorization" not in observed.lower()
    assert "addition" not in observed.lower()
    for case in cases:
        assert case.password not in observed
        assert json.dumps(case.expected_addition, ensure_ascii=False, separators=(",", ":")) not in observed


@pytest.mark.parametrize("case", POWERLIST_RUNTIME_CASES, ids=lambda case: case.provider)
async def test_powerlist_account_backed_share_runs_real_runtime_copy_and_cleans_mount(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    case: PowerListRuntimeCase,
) -> None:
    fake_server = PowerListRuntimeFakeServer(
        powerlist_cases=(case,),
        expected_openlist_token=POWERLIST_OPENLIST_TOKEN,
    )
    factory, app, runtime = await _start_runtime(
        monkeypatch,
        fake_server,
        token=POWERLIST_OPENLIST_TOKEN,
    )

    try:
        receipt = await runtime.facade.submit_share(
            raw_url=case.share_url,
            password=case.password,
            target_cid="0",
            target_type="115_normal",
        )
        await runtime.worker.join()

        task = await runtime.store.get_task(receipt.task_id)
        attempts = await runtime.store.list_attempts(receipt.task_id)
        assert task is not None
        assert task.provider == case.provider
        assert task.status is TaskStatus.SUCCESS
        assert task.error_code is None
        assert task.transfer_mode is TransferMode.OPENLIST_COPY
        assert fake_server.created_storage_summaries[case.share_id]["driver"] == case.share_driver
        assert fake_server.created_storage_summaries[case.share_id]["web_proxy"] is True
        assert fake_server.created_additions_validated == {case.share_id}
        assert fake_server.copy_submissions == 1
        assert fake_server.move_submissions == 0
        assert fake_server.v4_info_states[case.share_id] == [1, 2]
        assert fake_server.source_body_ranges == []
        assert fake_server.rapid_upload_calls == 0
        assert f"/115网盘/{case.file_name}" in fake_server.target_paths
        assert fake_server.deleted_share_ids == [case.share_id]
        assert fake_server.active_powerlist_storage_count == 0
        assert [attempt.phase for attempt in attempts] == [
            "submit",
            "source_metadata_bridge",
            "openlist_transfer",
        ]
        assert attempts[1].error_code == "SOURCE_HASH_UNAVAILABLE"
        assert task.source_temp_resource_id is not None
        resource = await runtime.store.get_temp_resource(task.source_temp_resource_id)
        assert resource is not None
        assert resource.cleanup_status == "done"
        assert [path for _method, _host, path in fake_server.request_trace] == [
            "/api/admin/storage/capabilities",
            "/api/admin/storage/create",
            "/api/fs/list",
            "/api/fs/get",
            "/api/admin/storage/list",
            "/api/fs/get",
            "/api/fs/copy",
            "/api/task/copy/info",
            "/api/task/copy/info",
            "/api/fs/get",
            "/api/admin/storage/delete",
        ]
        _assert_request_trace_is_safe(fake_server, caplog, (case,))
    finally:
        await factory.shutdown(app)


async def test_thunder_cas_without_working_189cloudpc_fails_before_copy(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    thunder = next(case for case in POWERLIST_RUNTIME_CASES if case.provider == "thunder_share")
    case = replace(thunder, file_name="Movie.CAS")
    fake_server = PowerListRuntimeFakeServer(
        powerlist_cases=(case,),
        expected_openlist_token=POWERLIST_OPENLIST_TOKEN,
        working_account_drivers={"ThunderBrowser"},
    )
    factory, app, runtime = await _start_runtime(
        monkeypatch,
        fake_server,
        token=POWERLIST_OPENLIST_TOKEN,
    )

    try:
        receipt = await runtime.facade.submit_share(
            raw_url=case.share_url,
            password=case.password,
            target_cid="0",
            target_type="115_normal",
        )
        await runtime.worker.join()

        task = await runtime.store.get_task(receipt.task_id)
        assert task is not None
        assert task.provider == "unknown"
        assert task.status is TaskStatus.FAILED
        assert task.error_code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
        assert "189CloudPC" in (task.error_message or "")
        assert fake_server.created_additions_validated == {case.share_id}
        assert fake_server.copy_submissions == 0
        assert fake_server.rapid_upload_calls == 0
        assert fake_server.source_body_ranges == []
        assert [path for _method, _host, path in fake_server.request_trace] == [
            "/api/admin/storage/capabilities",
            "/api/admin/storage/create",
            "/api/fs/list",
            "/api/fs/get",
            "/api/admin/storage/list",
        ]
        assert "/api/fs/copy" not in {path for _method, _host, path in fake_server.request_trace}
        _assert_request_trace_is_safe(fake_server, caplog, (case,))
    finally:
        await factory.shutdown(app)


def _guangya_gate_case(label: str) -> PowerListRuntimeCase:
    base = next(case for case in POWERLIST_RUNTIME_CASES if case.provider == "guangya_share")
    share_id = f"e2e-guangya-{label}"
    password = f"guangya-{label}-password-marker"
    return replace(
        base,
        share_url=f"https://www.guangyapan.com/s/{share_id}",
        share_id=share_id,
        password=password,
        expected_addition={**base.expected_addition, "share_id": share_id, "share_pwd": password},
        file_name=f"Guangya-{label.title()}.mkv",
    )


async def test_guangya_gate_serializes_direct_concurrent_runtime_runners(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first_case = _guangya_gate_case("first")
    second_case = _guangya_gate_case("second")
    fake_server = PowerListRuntimeFakeServer(
        powerlist_cases=(first_case, second_case),
        expected_openlist_token=POWERLIST_OPENLIST_TOKEN,
        block_first_copy_share_id=first_case.share_id,
        watched_second_create_share_id=second_case.share_id,
    )
    _install_runtime_fake(monkeypatch, fake_server)
    store = AsyncInMemoryNetdiskRapidStore()
    factory = NetdiskRapidRuntimeFactory(
        settings=_runtime_settings(fake_server, token=POWERLIST_OPENLIST_TOKEN),
        store=store,
    )
    config = runtime_factory_module.build_runtime_config(factory.settings)
    components = await factory._build_runtime_components(store, config)
    components.runner.ingest_executor.transfer_executor._poll_interval = 0
    service = NetdiskRapidTaskService(store=store, worker=None)
    first_receipt = await service.submit_share(
        raw_url=first_case.share_url,
        password=first_case.password,
        target_cid="0",
        target_type="115_normal",
    )
    second_receipt = await service.submit_share(
        raw_url=second_case.share_url,
        password=second_case.password,
        target_cid="0",
        target_type="115_normal",
    )

    first_task = asyncio.create_task(
        components.runner.run_task(
            first_receipt.task_id,
            WorkerTaskContext(first_receipt.task_id, cancel_requested=lambda: False),
        )
    )
    await asyncio.wait_for(fake_server.first_copy_entered.wait(), timeout=1)
    second_task = asyncio.create_task(
        components.runner.run_task(
            second_receipt.task_id,
            WorkerTaskContext(second_receipt.task_id, cancel_requested=lambda: False),
        )
    )
    second_while_first_was_blocked = await store.get_task(second_receipt.task_id)
    gate_held = False
    try:
        for _ in range(100):
            if second_while_first_was_blocked is not None and second_while_first_was_blocked.status is not TaskStatus.PENDING:
                break
            await asyncio.sleep(0)
            second_while_first_was_blocked = await store.get_task(second_receipt.task_id)
        gate_held = (
            second_while_first_was_blocked is not None
            and second_while_first_was_blocked.status is TaskStatus.DETECTING
            and not fake_server.second_storage_create_entered.is_set()
        )
    finally:
        fake_server.release_first_copy.set()
    await asyncio.wait_for(asyncio.gather(first_task, second_task), timeout=2)

    first = await store.get_task(first_receipt.task_id)
    second = await store.get_task(second_receipt.task_id)
    assert first is not None and first.status is TaskStatus.SUCCESS
    assert second is not None and second.status is TaskStatus.SUCCESS
    assert gate_held is True
    assert fake_server.second_storage_create_entered.is_set() is True
    assert fake_server.max_active_powerlist_storages == 1
    assert fake_server.copy_submissions == 2
    assert fake_server.events == [
        f"create:{first_case.share_id}",
        f"copy-enter:{first_case.share_id}",
        f"delete:{first_case.share_id}",
        f"create:{second_case.share_id}",
        f"copy-enter:{second_case.share_id}",
        f"delete:{second_case.share_id}",
    ]
    assert fake_server.target_paths == {
        f"/115网盘/{first_case.file_name}",
        f"/115网盘/{second_case.file_name}",
    }
    assert fake_server.deleted_share_ids == [first_case.share_id, second_case.share_id]
    _assert_request_trace_is_safe(fake_server, caplog, (first_case, second_case))
