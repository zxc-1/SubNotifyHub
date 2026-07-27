from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from urllib.parse import ParseResult, urlparse


@dataclass(frozen=True, slots=True)
class PowerListRuntimeCase:
    provider: str
    share_url: str
    share_id: str
    password: str
    share_driver: str
    account_driver: str
    expected_addition: dict[str, object]
    file_name: str


POWERLIST_OPENLIST_TOKEN = "Bearer powerlist-e2e-token-secret"
POWERLIST_RUNTIME_CASES = (
    PowerListRuntimeCase(
        "baidu_share",
        "https://pan.baidu.com/s/e2e-baidu",
        "e2e-baidu",
        "baidu-password-marker",
        "BaiduShare2",
        "BaiduNetdisk",
        {"root_folder_path": "/", "surl": "e2e-baidu", "pwd": "baidu-password-marker"},
        "Baidu-Movie.mkv",
    ),
    PowerListRuntimeCase(
        "189_share",
        "https://cloud.189.cn/t/share?code=e2e189",
        "e2e189",
        "189-password-marker",
        "189Share",
        "189CloudPC",
        {"root_folder_id": "", "share_id": "e2e189", "share_pwd": "189-password-marker"},
        "Cloud189-Movie.mkv",
    ),
    PowerListRuntimeCase(
        "thunder_share",
        "https://pan.xunlei.com/s/e2e-thunder",
        "e2e-thunder",
        "thunder-password-marker",
        "ThunderShare",
        "ThunderBrowser",
        {"root_folder_id": "", "share_id": "e2e-thunder", "share_pwd": "thunder-password-marker"},
        "Thunder-Movie.mkv",
    ),
    PowerListRuntimeCase(
        "guangya_share",
        "https://www.guangyapan.com/s/e2e-guangya",
        "e2e-guangya",
        "guangya-password-marker",
        "GuangYaPanShare",
        "GuangYaPan",
        {
            "root_folder_id": "",
            "share_id": "e2e-guangya",
            "share_pwd": "guangya-password-marker",
            "device_id": "",
            "page_size": 200,
            "order_by": 0,
            "sort_type": 0,
        },
        "Guangya-Movie.mkv",
    ),
)


class FakeResponse:
    def __init__(self, payload: dict[str, object], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.content = b""
        self.headers: dict[str, str] = {}

    def json(self) -> dict[str, object]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


@dataclass(slots=True)
class _MountedSource:
    storage_id: int
    case: PowerListRuntimeCase
    mount_path: str
    active: bool = True

    @property
    def source_path(self) -> str:
        return f"{self.mount_path}/{self.case.file_name}"


@dataclass(slots=True)
class _CopyTask:
    task_id: str
    mounted: _MountedSource
    info_calls: int = 0


class PowerListRuntimeFakeServer:
    base_url = "https://openlist.fake"
    file_size = 2_111_126_885

    def __init__(
        self,
        *,
        powerlist_cases: tuple[PowerListRuntimeCase, ...],
        expected_openlist_token: str,
        working_account_drivers: set[str] | None = None,
        block_first_copy_share_id: str | None = None,
        watched_second_create_share_id: str | None = None,
    ) -> None:
        self.powerlist_cases = {case.share_id: case for case in powerlist_cases}
        self.expected_openlist_token = expected_openlist_token
        self.working_account_drivers = (
            set(working_account_drivers) if working_account_drivers is not None else {case.account_driver for case in powerlist_cases}
        )
        self.block_first_copy_share_id = block_first_copy_share_id
        self.watched_second_create_share_id = watched_second_create_share_id
        self.request_trace: list[tuple[str, str, str]] = []
        self.created_storage_summaries: dict[str, dict[str, object]] = {}
        self.created_additions_validated: set[str] = set()
        self.deleted_share_ids: list[str] = []
        self.target_paths: set[str] = set()
        self.v4_info_states: dict[str, list[int]] = {case.share_id: [] for case in powerlist_cases}
        self.events: list[str] = []
        self.source_body_ranges: list[str] = []
        self.copy_submissions = 0
        self.move_submissions = 0
        self.rapid_upload_calls = 0
        self.first_copy_entered = asyncio.Event()
        self.release_first_copy = asyncio.Event()
        self.second_storage_create_entered = asyncio.Event()
        self.max_active_powerlist_storages = 0
        self._next_storage_id = 10
        self._next_copy_task_id = 1
        self._storages: dict[int, _MountedSource] = {}
        self._copy_tasks: dict[str, _CopyTask] = {}

    @property
    def active_powerlist_storage_count(self) -> int:
        return sum(storage.active for storage in self._storages.values())

    async def get(self, url: str, **kwargs: object) -> FakeResponse:
        parsed = urlparse(url)
        self._record("GET", parsed)
        if parsed.netloc != "openlist.fake":
            raise AssertionError(f"unexpected fake GET: {parsed.netloc}{parsed.path}")
        self._assert_auth(kwargs)
        if parsed.path == "/api/admin/storage/capabilities":
            providers = {
                case.provider: {
                    "provider": case.provider,
                    "configured": True,
                    "temporary_storage": True,
                }
                for case in self.powerlist_cases.values()
            }
            return self._ok({"version": 1, "providers": list(providers.values())})
        if parsed.path == "/api/admin/storage/list":
            accounts = [
                {
                    "id": index,
                    "driver": driver,
                    "mount_path": f"/Accounts/{driver}",
                    "status": "work",
                }
                for index, driver in enumerate(sorted(self.working_account_drivers), start=100)
            ]
            return self._ok(
                {
                    "content": [
                        {"id": 2, "driver": "115 Open", "mount_path": "/115网盘", "status": "work"},
                        *accounts,
                    ]
                }
            )
        raise AssertionError(f"unexpected fake GET: {parsed.netloc}{parsed.path}")

    async def post(self, url: str, **kwargs: object) -> FakeResponse:
        parsed = urlparse(url)
        self._record("POST", parsed)
        if parsed.netloc == "uplb.115.com":
            self.rapid_upload_calls += 1
            return FakeResponse({"status": 0})
        if parsed.netloc != "openlist.fake":
            raise AssertionError(f"unexpected fake POST: {parsed.netloc}{parsed.path}")
        self._assert_auth(kwargs)
        if parsed.path == "/api/admin/storage/create":
            return self._create_storage(kwargs)
        if parsed.path == "/api/admin/storage/delete":
            return self._delete_storage(kwargs)
        if parsed.path == "/api/fs/list":
            return self._list_storage(kwargs)
        if parsed.path == "/api/fs/get":
            return self._get_item(kwargs)
        if parsed.path == "/api/fs/copy":
            return await self._submit_copy(kwargs)
        if parsed.path == "/api/task/copy/info":
            return self._copy_info(kwargs)
        raise AssertionError(f"unexpected fake POST: {parsed.netloc}{parsed.path}")

    def _create_storage(self, kwargs: dict[str, object]) -> FakeResponse:
        payload = self._mapping(kwargs.get("json"), "storage create")
        addition_raw = payload.get("addition")
        if not isinstance(addition_raw, str):
            raise AssertionError("unexpected fake PowerList storage addition contract")
        try:
            addition = json.loads(addition_raw)
        except ValueError as exc:
            raise AssertionError("unexpected fake PowerList storage addition JSON") from exc
        if not isinstance(addition, dict):
            raise AssertionError("unexpected fake PowerList storage addition object")
        share_id = addition.get("surl") or addition.get("share_id")
        case = self.powerlist_cases.get(str(share_id or ""))
        if case is None:
            raise AssertionError("unexpected fake PowerList share identity")
        if addition != case.expected_addition:
            raise AssertionError(f"unexpected fake {case.provider} storage addition contract")
        mount_path = payload.get("mount_path")
        valid_request = (
            payload.get("driver") == case.share_driver
            and payload.get("web_proxy") is True
            and isinstance(mount_path, str)
            and mount_path.startswith("/SubNotifyHub-Rapid-")
        )
        if not valid_request or not isinstance(mount_path, str):
            raise AssertionError(f"unexpected fake {case.provider} storage create contract")

        storage_id = self._next_storage_id
        self._next_storage_id += 1
        mounted = _MountedSource(storage_id, case, mount_path)
        self._storages[storage_id] = mounted
        self.created_storage_summaries[case.share_id] = {
            "driver": case.share_driver,
            "mount_path": mount_path,
            "web_proxy": True,
        }
        self.created_additions_validated.add(case.share_id)
        self.events.append(f"create:{case.share_id}")
        if case.share_id == self.watched_second_create_share_id:
            self.second_storage_create_entered.set()
        self.max_active_powerlist_storages = max(
            self.max_active_powerlist_storages,
            self.active_powerlist_storage_count,
        )
        return self._ok({"id": storage_id})

    def _delete_storage(self, kwargs: dict[str, object]) -> FakeResponse:
        params = self._mapping(kwargs.get("params"), "storage delete")
        storage_id_text = params.get("id")
        if not isinstance(storage_id_text, str) or not storage_id_text.isdecimal():
            raise AssertionError("unexpected fake PowerList storage delete contract")
        mounted = self._storages.get(int(storage_id_text))
        if mounted is None or not mounted.active:
            raise AssertionError("unexpected fake PowerList storage delete identity")
        mounted.active = False
        self.deleted_share_ids.append(mounted.case.share_id)
        self.events.append(f"delete:{mounted.case.share_id}")
        return self._ok({})

    def _list_storage(self, kwargs: dict[str, object]) -> FakeResponse:
        payload = self._mapping(kwargs.get("json"), "list")
        mounted = self._mounted_for("mount_path", payload.get("path"))
        if mounted is None:
            return self._ok({"content": [], "total": 0})
        expected = {"path": mounted.mount_path, "page": 1, "per_page": 100, "refresh": True}
        if payload != expected:
            raise AssertionError(f"unexpected fake {mounted.case.provider} list contract")
        return self._ok(
            {
                "content": [
                    {
                        "name": mounted.case.file_name,
                        "path": mounted.source_path,
                        "size": self.file_size,
                        "is_dir": False,
                    }
                ],
                "total": 1,
            }
        )

    def _get_item(self, kwargs: dict[str, object]) -> FakeResponse:
        payload = self._mapping(kwargs.get("json"), "get")
        path = payload.get("path")
        if not isinstance(path, str):
            raise AssertionError("unexpected fake PowerList get contract")
        if path == "/115网盘":
            return self._ok({"path": path, "name": "115网盘", "size": 0, "is_dir": True})
        mounted = self._mounted_for("source_path", path)
        if mounted is not None:
            return self._ok(
                {
                    "path": path,
                    "name": mounted.case.file_name,
                    "size": self.file_size,
                    "is_dir": False,
                    "raw_url": f"{self.base_url}/raw/{mounted.case.file_name}",
                }
            )
        if path in self.target_paths:
            return self._ok(
                {
                    "path": path,
                    "name": path.rsplit("/", 1)[-1],
                    "size": self.file_size,
                    "is_dir": False,
                }
            )
        return FakeResponse({"code": 500, "message": "object not found"})

    async def _submit_copy(self, kwargs: dict[str, object]) -> FakeResponse:
        payload = self._mapping(kwargs.get("json"), "copy")
        mounted = self._mounted_for("mount_path", payload.get("src_dir"))
        if mounted is None:
            raise AssertionError("unexpected fake PowerList copy source")
        expected = {
            "src_dir": mounted.mount_path,
            "dst_dir": "/115网盘",
            "names": [mounted.case.file_name],
            "overwrite": False,
            "skip_existing": False,
        }
        if payload != expected:
            raise AssertionError(f"unexpected fake {mounted.case.provider} copy contract")

        self.copy_submissions += 1
        self.events.append(f"copy-enter:{mounted.case.share_id}")
        task_id = f"copy-{self._next_copy_task_id}"
        self._next_copy_task_id += 1
        self._copy_tasks[task_id] = _CopyTask(task_id, mounted)
        if mounted.case.share_id == self.block_first_copy_share_id:
            self.first_copy_entered.set()
            await self.release_first_copy.wait()
        return self._task_response(task_id, state=0, progress="0")

    def _copy_info(self, kwargs: dict[str, object]) -> FakeResponse:
        params = self._mapping(kwargs.get("params"), "copy info")
        task = self._copy_tasks.get(str(params.get("tid") or ""))
        if task is None:
            raise AssertionError("unexpected fake PowerList copy task identity")
        task.info_calls += 1
        state = 1 if task.info_calls == 1 else 2
        self.v4_info_states[task.mounted.case.share_id].append(state)
        if state == 2:
            self.target_paths.add(f"/115网盘/{task.mounted.case.file_name}")
        return self._task_response(task.task_id, state=state, progress="50" if state == 1 else "100")

    def _task_response(self, task_id: str, *, state: int, progress: str) -> FakeResponse:
        return self._ok(
            {
                "tasks": [
                    {
                        "id": task_id,
                        "state": state,
                        "status": "queued" if state == 0 else "uploading",
                        "progress": progress,
                        "total_bytes": str(self.file_size),
                    }
                ]
            }
        )

    def _mounted_for(self, attribute: str, value: object) -> _MountedSource | None:
        return next(
            (mounted for mounted in self._storages.values() if mounted.active and getattr(mounted, attribute) == value),
            None,
        )

    def _assert_auth(self, kwargs: dict[str, object]) -> None:
        headers = kwargs.get("headers")
        if not isinstance(headers, dict) or headers.get("Authorization") != self.expected_openlist_token:
            raise AssertionError("unexpected fake OpenList Authorization contract")

    def _record(self, method: str, parsed: ParseResult) -> None:
        self.request_trace.append((method, parsed.netloc, parsed.path))

    @staticmethod
    def _mapping(value: object, operation: str) -> dict[str, object]:
        if not isinstance(value, dict):
            raise AssertionError(f"unexpected fake PowerList {operation} contract")
        return value

    @staticmethod
    def _ok(data: object) -> FakeResponse:
        return FakeResponse({"code": 200, "data": data})
