# OpenList 统一入库 115 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 Rapid 新任务收敛为“OpenList 解析源 -> 可选 115 哈希秒传 -> OpenList copy/move -> 校验与清理”的唯一生产流程。

**Architecture:** 新增来源解析器、元数据秒传执行器和通用 OpenList transfer 执行器，由一个 ingest orchestrator 统一编排。任务持久化记录源处置类型与通用 transfer 绑定，解码时将旧 `openlist_move_*` 字段迁移到新字段。copy/move 共用提交、轮询、重试、取消和进度逻辑，只在 API 类型和源文件终态校验上区分。

**Tech Stack:** Python 3.12, dataclasses/Enum, asyncio, httpx, SQLite JSON KV, pytest/pytest-asyncio, Vue 3/Vitest.

## Global Constraints

- 新任务不完整读取文件计算 SHA1，不调用 115 SDK 普通上传。
- 只有同时持有 `TemporaryResourceRecord` 和当前 task owner 租约的路径可以 move。
- 只读临时挂载和用户持久路径只能 copy。
- OpenList 请求始终使用 `overwrite=false` 和 `skip_existing=false`。
- 历史 `runtime.db` 中的 transfer mode 和 `openlist_move_*` 记录必须可读、可恢复。
- 已证明 115 目标成功后，清理失败不改写成功结果。
- 不新增生产依赖，不修改用户未提交的 `2026-07-25-rapid-openlist-move-design.md`。

---

### Task 1: 建立统一来源与 transfer 持久化契约

**Files:**
- Modify: `services/netdisk_rapid/models.py`
- Modify: `services/netdisk_rapid/task_store.py`
- Modify: `services/netdisk_rapid/persistent_store.py`
- Modify: `services/netdisk_rapid/task_service.py`
- Test: `tests/unit/netdisk_rapid/test_models.py`
- Test: `tests/unit/netdisk_rapid/test_persistent_store_contract.py`
- Test: `tests/unit/netdisk_rapid/test_task_service_lifecycle.py`

**Interfaces:**
- Produces: `SourceDisposition`, `OpenListTransferOperation`, `TransferMode.OPENLIST_COPY`.
- Produces: `TransferTaskRecord.source_disposition`, `openlist_transfer_operation`, `openlist_transfer_task_id`, `openlist_transfer_source_path`, `openlist_transfer_target_path`, `openlist_transfer_retry_requested`.
- Consumes: existing JSON KV encoding and `TransferTaskPatch` read-modify-write behavior.

- [ ] **Step 1: Write failing model and persistence tests**

```python
assert SourceDisposition.OWNED_TEMPORARY.value == "owned_temporary"
assert OpenListTransferOperation.COPY.value == "copy"
assert TransferMode.OPENLIST_COPY.value == "openlist_copy"

updated = await store.update_task(
    "task-1",
    TransferTaskPatch(
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        openlist_transfer_operation=OpenListTransferOperation.COPY,
        openlist_transfer_task_id="copy-1",
        openlist_transfer_source_path="/share/Movie.mkv",
        openlist_transfer_target_path="/115网盘",
        openlist_transfer_retry_requested=True,
    ),
)
assert await store.get_task("task-1") == updated
```

新增旧 payload 迁移测试：仅存在 `openlist_move_task_id="move-1"` 等旧键时，解码结果必须得到 `operation=MOVE` 与对应通用字段。

- [ ] **Step 2: Run RED verification**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_models.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py
```

Expected: FAIL because the new enums and generic transfer fields do not exist.

- [ ] **Step 3: Implement model, patch, and decode migration**

```python
class SourceDisposition(str, Enum):
    OWNED_TEMPORARY = "owned_temporary"
    TEMPORARY_READONLY_MOUNT = "temporary_readonly_mount"
    PERSISTENT_PATH = "persistent_path"


class OpenListTransferOperation(str, Enum):
    COPY = "copy"
    MOVE = "move"
```

Update `_apply_task_patch` for every generic field. In `_decode_task`, map old move fields before enum decoding:

```python
if not data.get("openlist_transfer_task_id") and data.get("openlist_move_task_id"):
    data["openlist_transfer_operation"] = OpenListTransferOperation.MOVE.value
    data["openlist_transfer_task_id"] = data["openlist_move_task_id"]
    data["openlist_transfer_source_path"] = data.get("openlist_move_source_path")
    data["openlist_transfer_target_path"] = data.get("openlist_move_target_path")
    data["openlist_transfer_retry_requested"] = bool(data.get("openlist_move_retry_requested"))
```

Keep legacy enum values decodable but stop writing old move-binding fields. Update task retry/batch retry to use generic transfer fields.

- [ ] **Step 4: Run GREEN verification**

Run the Step 2 command. Expected: PASS.

### Task 2: 实现通用 OpenList copy/move 客户端和执行器

**Files:**
- Create: `services/netdisk_rapid/openlist_transfer_client.py`
- Create: `services/netdisk_rapid/openlist_transfer_executor.py`
- Modify: `services/netdisk_rapid/openlist_move_client.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_transfer_client.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_transfer_executor.py`

**Interfaces:**
- Consumes: `OpenListTransferOperation`, generic task binding fields, `OpenListMoveTargetResolver`.
- Produces: `OpenListTransferClient.submit/info/cancel/retry(operation, ...)`.
- Produces: `OpenListTransferExecutor.execute(record, resolved, ...) -> TransferUsecaseResult`.

- [ ] **Step 1: Write failing client tests for both operations**

```python
submission = await client.submit(OpenListTransferOperation.COPY, "/share/Movie.mkv", "/115网盘")
assert http.calls[0][1].endswith("/api/fs/copy")
assert http.calls[0][2]["json"] == {
    "src_dir": "/share",
    "dst_dir": "/115网盘",
    "names": ["Movie.mkv"],
    "overwrite": False,
    "skip_existing": False,
}
await client.info(OpenListTransferOperation.COPY, "copy-1")
assert http.calls[-1][1].endswith("/api/task/copy/info")
```

- [ ] **Step 2: Write failing executor tests**

Cover these exact branches:

```python
assert executor.operation_for(SourceDisposition.OWNED_TEMPORARY) is OpenListTransferOperation.MOVE
assert executor.operation_for(SourceDisposition.TEMPORARY_READONLY_MOUNT) is OpenListTransferOperation.COPY
assert executor.operation_for(SourceDisposition.PERSISTENT_PATH) is OpenListTransferOperation.COPY
```

Also prove copy success checks only the target, move success checks both target presence and source absence, a persisted task ID resumes without a second submit, and remote failure/cancel/retry preserve the selected operation.

- [ ] **Step 3: Run RED verification**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_transfer_client.py tests/unit/netdisk_rapid/test_openlist_transfer_executor.py
```

Expected: FAIL because both modules are missing.

- [ ] **Step 4: Implement client and executor**

Use one operation-to-endpoint mapping:

```python
def _endpoint(operation: OpenListTransferOperation, action: str) -> str:
    if action == "submit":
        return f"/api/fs/{operation.value}"
    return f"/api/task/{operation.value}/{action}"
```

The executor persists the generic binding immediately after submit, polls until terminal, reports `TaskStatus.MOVING` byte progress for both operations, verifies the destination, and verifies source absence only for move. Keep `OpenListMoveClient` as a legacy fixed-operation adapter so older internal imports remain readable during the transition.

- [ ] **Step 5: Run GREEN verification**

Run the Step 3 command. Expected: PASS.

### Task 3: 解析统一 OpenList 来源并实时清理受管资源

**Files:**
- Create: `services/netdisk_rapid/openlist_source_resolver.py`
- Create: `services/netdisk_rapid/managed_source_cleaner.py`
- Modify: `services/netdisk_rapid/openlist_fallback.py`
- Modify: `services/netdisk_rapid/dynamic_storage.py`
- Modify: `services/netdisk_rapid/task_store.py`
- Modify: `services/netdisk_rapid/persistent_store.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_source_resolver.py`
- Test: `tests/unit/netdisk_rapid/test_managed_source_cleaner.py`
- Test: `tests/unit/netdisk_rapid/test_dynamic_storage.py`

**Interfaces:**
- Produces: `ResolvedOpenListSource(source, range_reader, disposition, resource_id, release)`.
- Produces: `OpenListSourceResolver.resolve(record)` and `ManagedSourceCleaner.cleanup(resolved, task_id)`.
- Consumes: detector, `OpenListFallbackResolver`, `OpenListAdapter`, temporary resource store.

- [ ] **Step 1: Write failing resolver and cleanup tests**

Prove:

```python
assert (await resolver.resolve(quark_record)).disposition is SourceDisposition.OWNED_TEMPORARY
assert (await resolver.resolve(stock_share_record)).disposition is SourceDisposition.TEMPORARY_READONLY_MOUNT
assert (await resolver.resolve(openlist_path_record)).disposition is SourceDisposition.PERSISTENT_PATH
```

The no-owner and path-prefix-only cases must raise `OPENLIST_TRANSFER_SOURCE_NOT_OWNED`. Cleanup must release the task owner; delete a temporary storage/folder only after the final owner is released; mark cleanup failure without raising into a proven delivery result.

- [ ] **Step 2: Run RED verification**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_source_resolver.py tests/unit/netdisk_rapid/test_managed_source_cleaner.py tests/unit/netdisk_rapid/test_dynamic_storage.py
```

Expected: FAIL because the resolver/cleaner are missing and dynamic fallback does not expose its resource ID.

- [ ] **Step 3: Implement resolver and targeted cleanup**

Return the dynamic lease resource ID from `OpenListFallbackResolver.resolve_dynamic_share`. Add `has_active_temp_resource_owners(resource_id, now)` to both stores. The resolver persists source disposition/path/resource before any rapid attempt. The cleaner calls a release callback when present, releases the task owner, skips deletion while another owner is active, and otherwise calls the existing cleanup adapter for the exact resource.

- [ ] **Step 4: Run GREEN verification**

Run the Step 2 command. Expected: PASS.

### Task 4: 用唯一 ingest orchestrator 替换生产分支

**Files:**
- Create: `services/netdisk_rapid/openlist_rapid_executor.py`
- Create: `services/netdisk_rapid/ingest_executor.py`
- Modify: `services/netdisk_rapid/task_runner.py`
- Modify: `services/netdisk_rapid/runtime_factory.py`
- Modify: `services/netdisk_rapid/facade.py`
- Modify: `services/netdisk_rapid/share_lister.py`
- Modify: `tg_bot/features/rapid/service.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_rapid_executor.py`
- Test: `tests/unit/netdisk_rapid/test_ingest_executor.py`
- Test: `tests/unit/netdisk_rapid/test_task_runner.py`
- Test: `tests/unit/netdisk_rapid/test_runtime_factory.py`
- Test: `tests/unit/netdisk_rapid/test_share_lister.py`

**Interfaces:**
- Produces: `OpenListRapidExecutor.attempt(resolved, target_cid, target_type, progress_sink)`.
- Produces: `OpenListIngestExecutor.execute(record, progress_sink, cancel_requested)`.
- Consumes: source resolver, rapid executor, transfer executor, managed source cleaner.

- [ ] **Step 1: Write failing metadata-only rapid tests**

```python
result = await rapid.attempt(source_without_sha1, target_cid="0", target_type="115_normal")
assert result.success is False
assert result.error_code == "SOURCE_HASH_UNAVAILABLE"
assert reader.calls == []
```

With a valid OpenList SHA1, prove the reader is used only for preflight/preid/sign-check and a successful target result skips OpenList transfer.

- [ ] **Step 2: Write failing orchestrator and runner tests**

Cover:

1. Rapid success -> cleanup -> no transfer submit.
2. Missing hash -> copy/move according to disposition.
3. Rapid miss/auth/rate-limit/unconfigured -> transfer.
4. Transfer failure wins over the rapid error.
5. `NetdiskRapidTaskRunner` calls exactly one `execute` entry for every source type and no longer pre-routes quark/UC or rejects an unconfigured rapid target before OpenList fallback.

- [ ] **Step 3: Run RED verification**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_rapid_executor.py tests/unit/netdisk_rapid/test_ingest_executor.py tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_runtime_factory.py tests/unit/netdisk_rapid/test_share_lister.py
```

Expected: FAIL because the unified production graph is not wired.

- [ ] **Step 4: Implement and wire the unified graph**

The orchestrator is intentionally linear:

```python
resolved = await source_resolver.resolve(record)
rapid = await rapid_executor.attempt(resolved, record.target_cid, record.target_type, progress_sink)
if rapid.success:
    await cleaner.cleanup(resolved, record.task_id)
    return rapid
transfer = await transfer_executor.execute(record, resolved, progress_sink, cancel_requested)
if transfer.success:
    await cleaner.cleanup(resolved, record.task_id)
return transfer
```

Runtime factory must stop constructing `_RuntimeUploadFallback` for the Rapid worker. Task runner must remove the provider-specific `move_executor.can_handle` branch and target-transport fast rejection. Dynamic selection tasks acquire their own temporary-storage owner leases; the facade releases the selection-level hold after task creation.

- [ ] **Step 5: Run GREEN verification**

Run the Step 3 command. Expected: PASS.

### Task 5: 移除误导生产开关并完成端到端验收

**Files:**
- Modify: `frontend/src/features/config/components/panels/RapidPanel.vue`
- Modify: `frontend/src/features/rapid/utils.ts`
- Modify: `tg_bot/features/rapid/error_hints.py`
- Modify: `services/netdisk_rapid/README.md`
- Modify: `tests/integration/test_netdisk_rapid_fake_server.py`
- Modify: `tests/contract/test_netdisk_rapid_upload_fallback_contract.py`
- Test: `frontend/tests/unit/features/rapid/utils.test.ts`
- Test: relevant config panel tests discovered by `rg`.

**Interfaces:**
- Consumes: `target_hash_rapid`, `openlist_copy`, `openlist_move` production modes.
- Produces: user-visible wording “检查秒传 / OpenList 传输中 / 已入库”.

- [ ] **Step 1: Write failing integration and UI tests**

Extend the fake OpenList server with `/api/fs/copy` and `/api/task/copy/*`. Prove a readonly stock-share source copies once, an owned quark source first attempts metadata rapid when possible then moves on miss, no full-body GET occurs when SHA1 is absent, and no 115 SDK fallback call occurs.

Update frontend expectations so legacy modes remain readable but new production details present OpenList copy/move as one transfer concept.

- [ ] **Step 2: Run RED verification**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_netdisk_rapid_fake_server.py tests/contract/test_netdisk_rapid_upload_fallback_contract.py
cd frontend && pnpm vitest run tests/unit/features/rapid/utils.test.ts
```

Expected: FAIL until copy lifecycle and new wording exist.

- [ ] **Step 3: Implement UI/docs cleanup**

Remove visible hybrid-hash and SDK-upload fallback controls from `RapidPanel.vue`; retain backend decode/import compatibility for old settings. Update README routing and error hints. Do not delete historical transfer-mode rendering, because old task history remains readable.

- [ ] **Step 4: Run focused GREEN verification**

Run the Step 2 commands. Expected: PASS.

- [ ] **Step 5: Run complete verification and cleanup**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py tests/contract/test_netdisk_rapid_openlist_contract.py tests/contract/test_netdisk_rapid_upload_fallback_contract.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/netdisk_rapid tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache services/netdisk_rapid tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py
cd frontend && pnpm vitest run tests/unit/features/rapid
cd .. && npm run clean
git diff --check
git status --short
```

Expected: all selected tests/lint/format checks pass; cleanup removes generated caches; only intentional files and the pre-existing user documentation change remain in `git status`.
