# Rapid OpenList Move Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 SubNotifyHub 对自己创建的夸克/UC 临时来源在确认后只创建一次 OpenList move 任务，不再下载正文、全文哈希或调用 115 上传兜底。

**Architecture:** 在现有 `NetdiskRapidTaskRunner` 前增加一个只处理“已证明归属的临时源”的 `OpenListMoveExecutor`，其余 115 同盘接收和阿里秒传仍交给现有 usecase。独立的 move HTTP client 负责 OpenList API，目标解析器负责把 115 CID 映射到唯一 OpenList `115 Open` 挂载，executor 负责确认闸门、归属校验、任务 ID 持久化、进度轮询、取消和恢复。

**Tech Stack:** Python 3.12, asyncio, httpx-compatible shared client, dataclasses, SQLite JSON persistence, pytest, Vue 3/TypeScript/Vitest.

## Global Constraints

- 不新增生产依赖；复用现有 `p115client==0.0.9`、OpenList client 和 async store。
- 只放行 `TemporaryResourceRecord.resource_type == "provider_saved_share"` 且任务显式持有 `resource_id` 的源路径。
- 不根据 `SubNotifyHub-Rapid-*` 名称猜测归属；不移动用户持久路径或只读分享挂载。
- OpenList move 不可用或失败时，不回退到 copy、本地缓存、流式 SHA1 或 115 上传。
- 必须在 OpenList 返回 task ID 后立即持久化；重启时只恢复跟踪，不重复提交。
- OpenList HTTP 200 只表示已接受；只有 move task succeeded 且目标文件可见才标记 Rapid success。
- 对外任务视图不暴露 OpenList task ID、内部路径或 API 错误原文。
- 保留当前工作区中已完成的 115 SDK 上传修复；不回滚、不覆盖、不整仓格式化。
- 每项生产代码都必须先有能以预期原因失败的定向测试，然后再写最小实现。

---

## File Map

**Create**

- `services/netdisk_rapid/openlist_move_client.py`: move 请求、task info/cancel/retry 和响应解析。
- `services/netdisk_rapid/openlist_move_target.py`: 唯一 115 OpenList 挂载发现和 CID 到虚拟路径映射。
- `services/netdisk_rapid/openlist_move_executor.py`: 确认、所有权、提交、轮询、幂等、取消和清理编排。
- `tests/unit/netdisk_rapid/test_openlist_move_client.py`: OpenList move HTTP 契约。
- `tests/unit/netdisk_rapid/test_openlist_move_target.py`: 目标挂载/CID 路径解析。
- `tests/unit/netdisk_rapid/test_openlist_move_executor.py`: move 业务分支和不变量。

**Modify**

- `services/netdisk_rapid/models.py`: `moving`、`openlist_move` 和内部执行字段。
- `services/netdisk_rapid/task_store.py`, `services/netdisk_rapid/persistent_store.py`: 新字段 patch/持久化契约。
- `services/netdisk_rapid/task_service.py`: owned path 建任务、move 确认、恢复状态。
- `services/netdisk_rapid/openlist_fallback.py`, `services/netdisk_rapid/quark_share_bridge.py`, `services/netdisk_rapid/facade.py`: 传递临时 `resource_id` 并在正文读取前提供元数据预览。
- `services/netdisk_rapid/task_runner.py`, `services/netdisk_rapid/runtime_factory.py`: move executor 路由与运行时接线。
- `tg_bot/features/rapid/service.py`, `tg_bot/features/rapid/callbacks.py`: `moving` 活跃态和人类可读的移动确认文案。
- `frontend/src/features/rapid/types.ts`, `frontend/src/features/rapid/utils.ts`, `frontend/src/features/rapid/components/RapidTaskDetail.vue`: 移动状态、字节进度和确认文案。
- 对应 Python/Vitest/集成测试文件。

---

### Task 1: Add the persisted move state contract

**Files:**
- Modify: `services/netdisk_rapid/models.py`
- Modify: `services/netdisk_rapid/task_store.py`
- Modify: `services/netdisk_rapid/persistent_store.py`
- Modify: `services/netdisk_rapid/task_service.py`
- Test: `tests/unit/netdisk_rapid/test_models.py`
- Test: `tests/unit/netdisk_rapid/test_task_store.py`
- Test: `tests/unit/netdisk_rapid/test_persistent_store_contract.py`
- Test: `tests/unit/netdisk_rapid/test_task_service_lifecycle.py`

**Interfaces:**
- Produces: `TaskStatus.MOVING`, `TransferMode.OPENLIST_MOVE`.
- Produces on `TransferTaskRecord` and `TransferTaskPatch`: `owned_temp_resource_id`, `openlist_move_confirmed`, `openlist_move_task_id`, `openlist_move_source_path`, `openlist_move_target_path`.
- Produces: `NetdiskRapidTaskService.submit_owned_openlist_path(path: str, target_cid: str, target_type: TargetType, options: RapidOptions, owned_temp_resource_id: str) -> RapidSubmitReceipt`.

- [x] **Step 1: Write failing enum, patch, persistence, and confirmation tests**

```python
def test_openlist_move_contract_values() -> None:
    assert TaskStatus.MOVING.value == "moving"
    assert TransferMode.OPENLIST_MOVE.value == "openlist_move"


@pytest.mark.asyncio
async def test_confirm_openlist_move_sets_only_move_confirmation() -> None:
    service, store, worker = build_service()
    receipt = await service.submit_owned_openlist_path(
        path="/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv",
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(allow_upload_fallback=True),
        owned_temp_resource_id="quark-saved:task",
    )
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(
            status=TaskStatus.AWAITING_CONFIRMATION,
            pending_reason="openlist_move",
            pending_name="Movie.mkv",
        ),
    )

    await service.confirm_task(receipt.task_id)

    record = await store.get_task(receipt.task_id)
    assert record.openlist_move_confirmed is True
    assert record.upload_fallback_confirmed is False
    assert record.skip_confirm_gate is False
    assert worker.enqueued.count(receipt.task_id) == 2
```

- [x] **Step 2: Run RED tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_models.py tests/unit/netdisk_rapid/test_task_store.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py`

Expected: FAIL because `MOVING`, `OPENLIST_MOVE`, the record fields, and `submit_owned_openlist_path` do not exist.

- [x] **Step 3: Implement the minimal persisted contract**

```python
class TaskStatus(str, Enum):
    # existing values stay unchanged
    MOVING = "moving"


class TransferMode(str, Enum):
    # existing values stay unchanged
    OPENLIST_MOVE = "openlist_move"


@dataclass(frozen=True)
class TransferTaskRecord:
    # existing fields stay unchanged
    owned_temp_resource_id: str | None = None
    openlist_move_confirmed: bool = False
    openlist_move_task_id: str | None = None
    openlist_move_source_path: str | None = None
    openlist_move_target_path: str | None = None


@dataclass(frozen=True)
class TransferTaskPatch:
    # existing fields stay unchanged
    owned_temp_resource_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_confirmed: bool | None = None
    openlist_move_task_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_source_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_target_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
```

Update `_apply_task_patch`, running-status sets, task decode defaults, and `confirm_task` so `pending_reason == "openlist_move"` sets only `openlist_move_confirmed=True`. Implement `submit_owned_openlist_path` as a separate internal entry point that rejects a blank `owned_temp_resource_id` and passes it into `_create_task`; do not add ownership fields to the public API schema.

- [x] **Step 4: Run GREEN tests**

Run the Step 2 command.

Expected: all selected tests PASS, including a SQLite round trip that preserves all five internal fields.

- [x] **Step 5: Commit the contract slice**

```bash
git add services/netdisk_rapid/models.py services/netdisk_rapid/task_store.py services/netdisk_rapid/persistent_store.py services/netdisk_rapid/task_service.py tests/unit/netdisk_rapid/test_models.py tests/unit/netdisk_rapid/test_task_store.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py && git commit -m "feat(rapid): persist OpenList move execution state"
```

---

### Task 2: Carry explicit ownership from the Quark/UC bridge

**Files:**
- Modify: `services/netdisk_rapid/models.py`
- Modify: `services/netdisk_rapid/openlist_fallback.py`
- Modify: `services/netdisk_rapid/quark_share_bridge.py`
- Modify: `services/netdisk_rapid/facade.py`
- Test: `tests/unit/netdisk_rapid/test_quark_share_bridge.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_adapter_provider_bridge.py`
- Test: `tests/unit/netdisk_rapid/test_task_service_lifecycle.py`

**Interfaces:**
- Produces: `OpenListMovePreview(name: str, size: int)`.
- Produces: `OpenListFallbackResult.resource_id` and `QuarkSaveSelectionResult.resource_id`.
- Produces: `QuarkShareBridge.inspect_first_file(detected) -> OpenListMovePreview`.
- Consumes: `NetdiskRapidTaskService.submit_owned_openlist_path(path: str, target_cid: str, target_type: TargetType, options: RapidOptions, owned_temp_resource_id: str) -> RapidSubmitReceipt` from Task 1.

- [x] **Step 1: Write failing ownership and no-body-read tests**

```python
async def test_inspect_first_file_only_reads_share_metadata() -> None:
    bridge, quark_client, openlist_adapter = build_bridge()

    preview = await bridge.inspect_first_file(detected_share())

    assert preview == OpenListMovePreview(name="Movie.mkv", size=2_111_126_885)
    assert quark_client.create_folder_calls == []
    assert quark_client.save_entry_calls == []
    assert openlist_adapter.range_reader_calls == []


async def test_submit_selection_persists_exact_temp_resource_id() -> None:
    facade, store = build_facade_with_saved_selection(resource_id="quark-saved:selection-1")

    receipts = await facade.submit_selection(
        raw_url="https://pan.quark.cn/s/share",
        password=None,
        refs=["fid-1"],
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(allow_upload_fallback=True),
    )

    task = await store.get_task(receipts[0].task_id)
    assert task.owned_temp_resource_id == "quark-saved:selection-1"
```

- [x] **Step 2: Run RED tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_quark_share_bridge.py tests/unit/netdisk_rapid/test_openlist_adapter_provider_bridge.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py`

Expected: FAIL because preview and resource-id propagation do not exist.

- [x] **Step 3: Implement metadata preview and ownership propagation**

```python
@dataclass(frozen=True)
class OpenListMovePreview:
    name: str
    size: int


@dataclass(frozen=True)
class OpenListFallbackResult:
    source: SourceObject
    range_reader: RangeReader | None
    release: Callable[[], Awaitable[None]] | None = None
    resource_id: str | None = None


@dataclass(frozen=True)
class QuarkSaveSelectionResult:
    paths: list[str]
    resource_id: str
    release: Callable[[], Awaitable[None]] | None = None
```

Implement `inspect_first_file` by reusing `open_share` and `_first_file` and returning only the entry name and size. Make `resolve` return the exact resource ID registered before save. Make `save_selection` return its exact resource ID. In `NetdiskRapidFacade.submit_selection`, call `submit_owned_openlist_path` for bridge paths and pass `saved.resource_id`; dynamic/read-only paths continue using the ordinary method and do not gain move eligibility.

- [x] **Step 4: Run GREEN tests**

Run the Step 2 command.

Expected: all selected tests PASS and no preview test observes folder creation, save, link, or range-reader calls.

- [x] **Step 5: Commit the ownership slice**

```bash
git add services/netdisk_rapid/models.py services/netdisk_rapid/openlist_fallback.py services/netdisk_rapid/quark_share_bridge.py services/netdisk_rapid/facade.py tests/unit/netdisk_rapid/test_quark_share_bridge.py tests/unit/netdisk_rapid/test_openlist_adapter_provider_bridge.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py && git commit -m "feat(rapid): carry owned temporary source identity"
```

---

### Task 3: Implement the OpenList move HTTP contract

**Files:**
- Create: `services/netdisk_rapid/openlist_move_client.py`
- Create: `tests/unit/netdisk_rapid/test_openlist_move_client.py`

**Interfaces:**
- Produces: `OpenListMoveTask(task_id, state, status, progress, total_bytes, error)`.
- Produces: `OpenListMoveSubmission(task: OpenListMoveTask | None)`.
- Produces: `OpenListMoveClient.submit`, `info`, `cancel`, and `retry`.

- [x] **Step 1: Write failing request/response contract tests**

```python
async def test_submit_move_uses_one_exact_name_without_overwrite() -> None:
    http = FakeHttp(
        {"code": 200, "data": {"tasks": [{"id": "move-1", "state": "pending", "progress": 0, "total_bytes": 10}]}}
    )
    client = OpenListMoveClient(base_url="https://openlist.example", token="secret", http_client=http)

    submission = await client.submit("/夸克网盘/tmp/Movie.mkv", "/115网盘/秒传")

    assert http.calls == [
        (
            "/api/fs/move",
            {
                "src_dir": "/夸克网盘/tmp",
                "dst_dir": "/115网盘/秒传",
                "names": ["Movie.mkv"],
                "overwrite": False,
                "skip_existing": False,
            },
        )
    ]
    assert submission.task.task_id == "move-1"


async def test_info_rejects_non_object_task_data_without_leaking_token() -> None:
    client = OpenListMoveClient(
        base_url="https://openlist.example",
        token="secret",
        http_client=FakeHttp({"code": 200, "data": []}),
    )
    with pytest.raises(NetdiskRapidError) as exc:
        await client.info("move-1")
    assert exc.value.code == "OPENLIST_MOVE_RESPONSE_INVALID"
    assert "secret" not in exc.value.message
```

- [x] **Step 2: Run RED tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_move_client.py`

Expected: FAIL because the module does not exist.

- [x] **Step 3: Implement the focused client**

```python
@dataclass(frozen=True, slots=True)
class OpenListMoveTask:
    task_id: str
    state: str
    status: str
    progress: float
    total_bytes: int
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state in {"succeeded", "success"}

    @property
    def terminal(self) -> bool:
        return self.state in {"succeeded", "success", "failed", "canceled", "cancelled"}


@dataclass(frozen=True, slots=True)
class OpenListMoveSubmission:
    task: OpenListMoveTask | None


```

The client exposes these exact coroutine signatures: `submit(source_path: str, destination_dir: str) -> OpenListMoveSubmission`, `info(task_id: str) -> OpenListMoveTask`, `cancel(task_id: str) -> None`, and `retry(task_id: str) -> None`.

The implementation must validate absolute paths, reject root/basename anomalies, clamp progress to `0..100`, reject booleans as numbers, sanitize error text with the OpenList token, and map transport/business failures to `OPENLIST_MOVE_REQUEST_FAILED`, `OPENLIST_MOVE_AUTH_FAILED`, `OPENLIST_MOVE_RESPONSE_INVALID`, or `OPENLIST_MOVE_TASK_FAILED`. Use `POST /api/task/move/info|cancel|retry` with query parameter `tid`; never list all OpenList tasks to identify this task.

- [x] **Step 4: Run GREEN tests**

Run the Step 2 command.

Expected: all move client tests PASS, including immediate-completion responses with no task list and malformed-response cases.

- [x] **Step 5: Commit the transport slice**

```bash
git add services/netdisk_rapid/openlist_move_client.py tests/unit/netdisk_rapid/test_openlist_move_client.py && git commit -m "feat(rapid): add OpenList move task client"
```

---

### Task 4: Resolve a verified OpenList 115 destination

**Files:**
- Create: `services/netdisk_rapid/openlist_move_target.py`
- Create: `tests/unit/netdisk_rapid/test_openlist_move_target.py`

**Interfaces:**
- Produces: `Pan115CidPathGateway.get_directory_path(cid: str) -> str`.
- Produces: `OpenListMoveTargetResolver.resolve(target_cid: str) -> str`.
- Consumes: `OpenListHttpApiClient.list_storages()` and `get_path_item()`.

- [x] **Step 1: Write failing root/custom/ambiguous target tests**

```python
async def test_root_cid_maps_to_the_only_working_115_open_mount() -> None:
    resolver = build_resolver(storages=[OpenListStorageView(6, "115 Open", "/115网盘", "work")])
    assert await resolver.resolve("0") == "/115网盘"


async def test_custom_cid_is_resolved_and_verified_inside_mount() -> None:
    gateway = FakeCidPathGateway({"99": "/秒传/电影"})
    resolver = build_resolver(cid_gateway=gateway, existing={"/115网盘/秒传/电影": {"is_dir": True}})
    assert await resolver.resolve("99") == "/115网盘/秒传/电影"


async def test_multiple_115_mounts_fail_instead_of_guessing() -> None:
    resolver = build_resolver(
        storages=[
            OpenListStorageView(6, "115 Open", "/115-A", "work"),
            OpenListStorageView(7, "115 Open", "/115-B", "work"),
        ]
    )
    with pytest.raises(NetdiskRapidError) as exc:
        await resolver.resolve("0")
    assert exc.value.code == "OPENLIST_MOVE_TARGET_AMBIGUOUS"
```

- [x] **Step 2: Run RED tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_move_target.py`

Expected: FAIL because the resolver module does not exist.

- [x] **Step 3: Implement CID and mount resolution**

```python
class Pan115CidPathGateway:
    def __init__(self, sdk_client: object) -> None:
        self._sdk_client = sdk_client

    async def get_directory_path(self, cid: str) -> str:
        if cid == "0":
            return "/"
        from p115client.tool.attr import get_path

        value = await get_path(
            self._sdk_client,
            cid,
            ensure_file=False,
            refresh=True,
            escape=False,
            async_=True,
        )
        return _normalized_relative_path(value)


class OpenListMoveTargetResolver:
    async def resolve(self, target_cid: str) -> str:
        storages = await self._openlist_api.list_storages()
        candidates = [s for s in storages if s.driver == "115 Open" and s.status == "work"]
        if not candidates:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_NOT_CONFIGURED", "OpenList 115 target is not configured")
        if len(candidates) != 1:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_AMBIGUOUS", "multiple OpenList 115 targets are active")
        relative = await self._cid_gateway.get_directory_path(_normalized_cid(target_cid))
        destination = _join_inside_mount(candidates[0].mount_path, relative)
        item = await self._openlist_api.get_path_item(destination)
        if item.get("is_dir") is not True:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target is not a directory")
        return destination
```

Test path traversal, blank/non-numeric CID, disabled storage, zero/multiple candidates, missing destination, non-directory destination, and SDK error sanitization. Do not fall back to `/115网盘` when a custom CID fails.

- [x] **Step 4: Run GREEN tests**

Run the Step 2 command.

Expected: all target resolver tests PASS.

- [x] **Step 5: Commit the target slice**

```bash
git add services/netdisk_rapid/openlist_move_target.py tests/unit/netdisk_rapid/test_openlist_move_target.py && git commit -m "feat(rapid): resolve verified OpenList 115 targets"
```

---

### Task 5: Execute exactly one owned-source move

**Files:**
- Create: `services/netdisk_rapid/openlist_move_executor.py`
- Create: `tests/unit/netdisk_rapid/test_openlist_move_executor.py`
- Modify: `services/netdisk_rapid/openlist_fallback.py`
- Modify: `services/netdisk_rapid/task_store.py`

**Interfaces:**
- Produces: `OpenListMoveExecutor.can_handle(record) -> bool`.
- Produces: `OpenListMoveExecutor.execute(record, *, progress_sink, cancel_requested) -> TransferUsecaseResult`.
- Consumes: Tasks 1-4 contracts.

- [x] **Step 1: Write failing confirmation, one-submit, progress, ownership, resume, and cancellation tests**

```python
async def test_unconfirmed_quark_task_stops_before_save_move_hash_or_upload() -> None:
    executor, deps, record = build_executor_record(provider="quark_share", confirmed=False)

    result = await executor.execute(record, progress_sink=deps.progress, cancel_requested=lambda: False)

    assert result.pending_reason == "openlist_move"
    assert result.pending_name == "Movie.mkv"
    assert result.pending_size == 2_111_126_885
    assert deps.bridge.resolve_calls == []
    assert deps.move_client.submit_calls == []
    assert deps.range_reader.calls == []
    assert deps.material_resolver.calls == []
    assert deps.uploader.calls == []


async def test_confirmed_owned_source_submits_once_and_streams_progress() -> None:
    executor, deps, record = build_executor_record(provider="quark_share", confirmed=True)
    deps.move_client.states = [
        OpenListMoveTask("move-1", "running", "uploading", 25.0, 100, None),
        OpenListMoveTask("move-1", "succeeded", "done", 100.0, 100, None),
    ]

    result = await executor.execute(record, progress_sink=deps.progress, cancel_requested=lambda: False)

    assert result.success is True
    assert result.transfer_mode is TransferMode.OPENLIST_MOVE
    assert deps.move_client.submit_calls == [("/夸克网盘/tmp/Movie.mkv", "/115网盘")]
    assert deps.progress.calls == [(TaskStatus.MOVING, 25, 100), (TaskStatus.MOVING, 100, 100)]
    saved = await deps.store.get_task(record.task_id)
    assert saved.openlist_move_task_id == "move-1"


async def test_persisted_move_id_resumes_polling_without_second_submit() -> None:
    executor, deps, record = build_executor_record(confirmed=True, move_task_id="move-1")
    deps.move_client.states = [OpenListMoveTask("move-1", "succeeded", "done", 100.0, 100, None)]

    result = await executor.execute(record, progress_sink=deps.progress, cancel_requested=lambda: False)

    assert result.success is True
    assert deps.move_client.submit_calls == []
    assert deps.move_client.info_calls == ["move-1"]
```

- [x] **Step 2: Run RED tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_move_executor.py`

Expected: FAIL because the executor does not exist.

- [x] **Step 3: Implement the executor state machine**

```python
class OpenListMoveExecutor:
    def can_handle(self, record: TransferTaskRecord) -> bool:
        return record.provider in {"quark_share", "uc_share"} or bool(record.owned_temp_resource_id)

    async def execute(
        self,
        record: TransferTaskRecord,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        preview = await self._preview(record)
        if self._needs_confirmation(record, preview) and not record.openlist_move_confirmed:
            return TransferUsecaseResult(
                False,
                TransferMode.OPENLIST_MOVE,
                pending_reason="openlist_move",
                pending_name=preview.name,
                pending_size=preview.size,
            )
        owned = await self._resolve_owned_source(record)
        destination = record.openlist_move_target_path or await self._target_resolver.resolve(record.target_cid)
        await self._assert_owned(record, owned)
        task_id = record.openlist_move_task_id
        if task_id is None:
            submission = await self._move_client.submit(owned.source.path, destination)
            task_id = submission.task.task_id if submission.task is not None else None
            await self._persist_binding(record.task_id, owned, destination, task_id)
        return await self._wait_for_terminal(record, owned, destination, task_id, progress_sink, cancel_requested)
```

Implement these invariants in real code:

- `_assert_owned` loads `record.owned_temp_resource_id` (or the exact bridge result ID), requires `provider_saved_share`, checks the source path with component-aware containment, and requires an active owner lease for this task. Add a store method `has_active_temp_resource_owner(resource_id, owner_id, now)` instead of reading store internals.
- The bridge source is resolved only after confirmation. The returned exact resource ID is patched into the task before move submission.
- `_persist_binding` writes source, target, resource, and move task ID in one task patch immediately after submission.
- If submission completes synchronously with no task ID, verify destination presence and source absence before success.
- Poll only `info(task_id)` at a one-second production interval; tests inject `poll_interval=0`.
- Convert percentage to bytes with `round(total * progress / 100)`, clamp it, and suppress duplicate progress updates.
- On cancellation, call `cancel(task_id)` once and return `OPENLIST_MOVE_CANCELLED` only after the remote task is terminal.
- On a failed task, return sanitized OpenList error as `OPENLIST_MOVE_TASK_FAILED`; never call another transfer mechanism.
- On retry with a persisted failed task ID, call `retry(task_id)` once and keep the same ID.
- Verify `posixpath.join(destination, source.name)` through OpenList before success.
- Release the single-file bridge temp folder after delivery. Shared selection folders remain under their existing lease until all child moves finish and the cleanup service removes the empty folder.

- [x] **Step 4: Run GREEN and focused regression tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_move_executor.py tests/unit/netdisk_rapid/test_quark_share_bridge.py tests/unit/netdisk_rapid/test_temporary_marker.py`

Expected: all selected tests PASS; assertions prove zero body-read/hash/rapid/uploader calls on the move branch.

- [x] **Step 5: Commit the executor slice**

```bash
git add services/netdisk_rapid/openlist_move_executor.py services/netdisk_rapid/openlist_fallback.py services/netdisk_rapid/task_store.py tests/unit/netdisk_rapid/test_openlist_move_executor.py tests/unit/netdisk_rapid/test_quark_share_bridge.py tests/unit/netdisk_rapid/test_temporary_marker.py && git commit -m "feat(rapid): move owned OpenList sources exactly once"
```

---

### Task 6: Route and resume move tasks in the runtime

**Files:**
- Modify: `services/netdisk_rapid/task_runner.py`
- Modify: `services/netdisk_rapid/runtime_factory.py`
- Modify: `services/netdisk_rapid/task_service.py`
- Test: `tests/unit/netdisk_rapid/test_task_runner.py`
- Test: `tests/unit/netdisk_rapid/test_runtime_factory.py`
- Test: `tests/unit/netdisk_rapid/test_worker_lifecycle.py`

**Interfaces:**
- Consumes: `OpenListMoveExecutor` from Task 5.
- Preserves: the existing `NetdiskRapidUsecase` path for 115 receive, Ali rapid, and non-owned OpenList API tasks.

- [x] **Step 1: Write failing routing and restart tests**

```python
async def test_runner_routes_owned_quark_task_before_direct_115_transport_check() -> None:
    move_executor = FakeMoveExecutor(result=TransferUsecaseResult(True, TransferMode.OPENLIST_MOVE))
    runner, store, usecase = build_runner(move_executor=move_executor, target_configured={"115_normal": False})
    task = await create_task(store, provider="quark_share", owned_temp_resource_id="quark-saved:1")

    await runner.run_task(task.task_id, NoCancelContext())

    assert move_executor.executed == [task.task_id]
    assert usecase.calls == []
    assert (await store.get_task(task.task_id)).status is TaskStatus.SUCCESS


async def test_resume_moving_task_keeps_remote_task_id() -> None:
    service, store, worker = build_service()
    task = await create_task(store, status=TaskStatus.MOVING, openlist_move_task_id="move-1")

    resumed = await service.resume_pending_and_interrupted()

    assert resumed == (task.task_id,)
    latest = await store.get_task(task.task_id)
    assert latest.status is TaskStatus.PENDING
    assert latest.openlist_move_task_id == "move-1"
```

- [x] **Step 2: Run RED tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_runtime_factory.py tests/unit/netdisk_rapid/test_worker_lifecycle.py`

Expected: FAIL because the runner and factory have no move executor wiring and `moving` is not resumable.

- [x] **Step 3: Wire runtime dependencies and route before legacy transfer**

```python
class NetdiskRapidTaskRunner:
    def __init__(self, *, store, usecase, target_configured=None, move_executor=None) -> None:
        self.store = store
        self.usecase = usecase
        self.target_configured = dict(target_configured or {})
        self.move_executor = move_executor

    async def _execute(self, record: TransferTaskRecord, context: object) -> TransferUsecaseResult:
        progress_sink = self._task_progress_sink(record.task_id)
        if self.move_executor is not None and self.move_executor.can_handle(record):
            return await self.move_executor.execute(
                record,
                progress_sink=progress_sink,
                cancel_requested=lambda: self._cancel_requested(context),
            )
        return await self._execute_legacy(record, progress_sink)
```

Resolve the provider before deciding whether direct 115 transport is required. Move-eligible tasks rely on the OpenList target mount and must not be rejected merely because the direct cookie target is disabled. Instantiate one shared `OpenListMoveClient`, `Pan115CidPathGateway`, `OpenListMoveTargetResolver`, and `OpenListMoveExecutor` in `runtime_factory.py`; inject the same store, detector, bridge resolver, OpenList adapter, and HTTP proxy already used by the runtime. Include `TaskStatus.MOVING` in running, batch-nonterminal, temp-resource-holding, and resume sets.

- [x] **Step 4: Run GREEN and existing Rapid runner tests**

Run the Step 2 command.

Expected: all selected tests PASS; runtime graph tests assert the move executor shares the real OpenList client and bridge objects.

- [x] **Step 5: Commit the runtime slice**

```bash
git add services/netdisk_rapid/task_runner.py services/netdisk_rapid/runtime_factory.py services/netdisk_rapid/task_service.py tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_runtime_factory.py tests/unit/netdisk_rapid/test_worker_lifecycle.py && git commit -m "feat(rapid): route owned sources through OpenList move"
```

---

### Task 7: Show only readable move confirmation and live progress

**Files:**
- Modify: `tg_bot/features/rapid/service.py`
- Modify: `tg_bot/features/rapid/callbacks.py`
- Modify: `frontend/src/features/rapid/types.ts`
- Modify: `frontend/src/features/rapid/utils.ts`
- Modify: `frontend/src/features/rapid/components/RapidTaskDetail.vue`
- Test: `tests/unit/test_tg_rapid_terminal_notification.py`
- Test: `tests/unit/test_tg_rapid_callbacks_config.py`
- Test: `frontend/tests/unit/features/rapid/utils.test.ts`
- Test: `frontend/tests/unit/features/rapid/store.test.ts`
- Test: `frontend/tests/e2e/rapid-attempts.spec.ts`

**Interfaces:**
- Consumes: public task status `moving` and pending reason `openlist_move`.
- Produces: user-facing labels only; no new backend API fields.

- [x] **Step 1: Write failing readable-state tests**

```typescript
it('renders OpenList movement as a live byte-progress task', () => {
  expect(statusMeta('moving')).toEqual({ label: '移动中', tone: 'running' })
  expect(isRunningTask('moving')).toBe(true)
  expect(isByteProgressTask('moving')).toBe(true)
})

it('summarizes move confirmation without technical details', () => {
  const text = taskSummary(makeTask({
    status: 'awaiting_confirmation',
    pending_reason: 'openlist_move',
    pending_name: 'Movie.mkv',
  }))
  expect(text).toContain('确认后开始移动到 115')
  expect(text).not.toContain('OpenList')
  expect(text).not.toContain('task_id')
})
```

```python
async def test_move_confirmation_uses_one_plain_language_message(monkeypatch) -> None:
    task = SimpleNamespace(
        task_id="task-1",
        status="awaiting_confirmation",
        pending_reason="openlist_move",
        pending_name="Movie.mkv",
        total_bytes=100,
        provider="quark_share",
        error_code=None,
        error_message=None,
    )
    text, keyboard = build_pending_confirmation(task)
    assert "确认后开始移动到 115" in text
    assert "OpenList" not in text
    assert len(keyboard["inline_keyboard"][0]) == 2
```

- [x] **Step 2: Run RED frontend and TG tests**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_callbacks_config.py`

Run:
`cd frontend && npm run test:unit -- --run tests/unit/features/rapid/utils.test.ts tests/unit/features/rapid/store.test.ts`

Expected: FAIL because `moving` and `openlist_move` have no readable mapping.

- [x] **Step 3: Implement the presentation mapping**

```typescript
export type TaskStatus =
  | 'pending'
  // existing values stay unchanged
  | 'moving'

export const STATUS_META = {
  // existing entries stay unchanged
  moving: { label: '移动中', tone: 'running' },
}

const BYTE_PROGRESS_STATES = new Set(['hashing', 'uploading', 'moving'])
```

Map `pending_reason === 'openlist_move'` to button label `确认移动` and sentence `确认后开始移动到 115`。Add `moving` to TG active-state sets. Keep OpenList task IDs, internal phase names, and raw errors out of the detail component.

- [x] **Step 4: Run GREEN UI/TG tests and e2e detail test**

Run both Step 2 commands, then:
`cd frontend && npx playwright test tests/e2e/rapid-attempts.spec.ts --project=chromium`

Expected: all selected tests PASS; the e2e drawer shows changing byte progress and no technical move metadata.

- [x] **Step 5: Commit the presentation slice**

```bash
git add tg_bot/features/rapid/service.py tg_bot/features/rapid/callbacks.py frontend/src/features/rapid/types.ts frontend/src/features/rapid/utils.ts frontend/src/features/rapid/components/RapidTaskDetail.vue tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_callbacks_config.py frontend/tests/unit/features/rapid/utils.test.ts frontend/tests/unit/features/rapid/store.test.ts frontend/tests/e2e/rapid-attempts.spec.ts && git commit -m "feat(rapid): show readable OpenList move progress"
```

---

### Task 8: Prove the end-to-end move lifecycle and clean the tree

**Files:**
- Modify: `tests/integration/test_netdisk_rapid_fake_server.py`
- Modify: `tests/contract/test_netdisk_rapid_e2e_contract.py`
- Modify: `services/netdisk_rapid/README.md`

**Interfaces:**
- Validates all earlier tasks together; produces no new runtime interface.

- [x] **Step 1: Add a failing fake-server lifecycle test**

```python
async def test_owned_quark_source_moves_once_after_confirmation_without_body_read(fake_server) -> None:
    runtime = await build_runtime(fake_server)
    receipt = await runtime.facade.submit_share(
        raw_url=fake_server.quark_share_url,
        password=None,
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(allow_upload_fallback=True),
    )
    await runtime.worker.join()
    assert (await runtime.store.get_task(receipt.task_id)).status is TaskStatus.AWAITING_CONFIRMATION

    await runtime.facade.confirm_task(receipt.task_id)
    await runtime.worker.join()

    task = await runtime.store.get_task(receipt.task_id)
    assert task.status is TaskStatus.SUCCESS
    assert task.transfer_mode is TransferMode.OPENLIST_MOVE
    assert fake_server.move_submissions == 1
    assert fake_server.source_body_gets == 0
    assert fake_server.rapid_upload_calls == 0
    assert fake_server.upload_fallback_calls == 0
```

- [x] **Step 2: Run the integration test RED**

Run:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_netdisk_rapid_fake_server.py`

Expected: the new lifecycle test FAILS until fake OpenList move endpoints and the full runtime path are connected.

- [x] **Step 3: Complete fake endpoints and stable documentation**

Make the fake server expose `/api/fs/move`, `/api/task/move/info`, `/api/task/move/cancel`, `/api/task/move/retry`, storage discovery, target `fs/get`, and a deterministic `pending -> running -> succeeded` sequence. Update `README.md` with this stable routing table only:

```markdown
- 115 分享：115 同盘接收。
- 阿里分享：原生哈希秒传。
- SubNotifyHub 创建的夸克/UC 临时来源：确认后由 OpenList 移动到 115。
- 用户持久路径和只读分享挂载：不自动移动。
```

- [x] **Step 4: Run the complete focused verification ladder**

Run Python Rapid tests:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid tests/contract/test_netdisk_rapid_115_contract.py tests/contract/test_netdisk_rapid_upload_fallback_contract.py tests/contract/test_netdisk_rapid_e2e_contract.py tests/integration/test_netdisk_rapid_fake_server.py`

Run TG tests:
`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_callbacks_config.py`

Run frontend tests and build:
`cd frontend && npm run test:unit -- --run && npm run typecheck && npm run build`

Run lint/format/diff checks from repository root:
`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/netdisk_rapid tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py`

`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache services/netdisk_rapid tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py`

`git diff --check`

Expected: every command exits 0 with no warnings introduced by this change.

- [ ] **Step 5: Perform one reversible live smoke test**

> 未执行：当前收尾不写入真实网盘。自动化 fake-server 生命周期已覆盖单次 move、零正文读取、零 115 上传/兜底和源/目标可见性；真实小文件烟测仍是独立的人工验收项。

Use a tiny file saved by SubNotifyHub into a fresh `SubNotifyHub-Rapid-smoke-*` Quark/UC temporary directory, target a dedicated empty child under `/115网盘`, confirm once, and record these assertions:

```text
Rapid status: awaiting_confirmation -> moving -> success
OpenList move submissions: 1
SubNotifyHub source body reads: 0
Destination file: present
Owned temporary source file: absent
Owned temporary folder: cleaned or cleanup_status=pending for the existing cleanup loop
```

Delete only the smoke-test destination file/folder and the task-owned temporary folder after capturing evidence. Do not retry the old 2.11 GB failed task because its source resource is already `cleanup_status=done`.

- [x] **Step 6: Clean transients and inspect final scope**

Run:
`npm run clean && git status --short && git diff --stat && git diff --check`

Expected: transient checker reports `[OK] transients is clean`; status contains only intentional source/test/doc changes.

- [x] **Step 7: Commit the integration slice**

```bash
git add tests/integration/test_netdisk_rapid_fake_server.py tests/contract/test_netdisk_rapid_e2e_contract.py services/netdisk_rapid/README.md && git commit -m "test(rapid): prove one-shot OpenList move lifecycle"
```
