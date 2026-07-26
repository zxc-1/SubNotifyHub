# Rapid Failed Task Delete and Media Confidence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 允许管理员只删除本地独立失败任务及其尝试历史，并阻止 `83 4K.mkv` 这类低信息纯数字文件名错误命中 TMDB。

**Architecture:** 删除规则收口在 `NetdiskRapidTaskService`，store 只原子移除 task/attempt 持久化记录，facade 和 FastAPI route 保持薄转发。Rapid 媒体装饰在调用现有 TMDB matcher 前用既有文件名解析器执行保守短路；前端通过统一 store action 收敛列表、media 和 drawer 状态。

**Tech Stack:** Python 3.12, FastAPI, aiosqlite, pytest, Vue 3, Pinia, TypeScript, Vitest, Playwright.

## Global Constraints

- 只删除 Rapid 本地 `failed` 独立任务和 `attempt:{task_id}` 记录；不调用 115、OpenList、夸克或任何 provider 的删除/取消 API。
- 含 `batch_id` 或 `parent_task_id` 的任务不可删除；非 `failed` 状态不可删除。
- 不修改数据库 schema，不新增生产依赖，不修改全局 TMDB 评分策略。
- `83 4K.mkv` 和 `84.2160p.mkv` 不调用 TMDB；`1917.2019.mkv`、季集标记和外部 ID 仍进入现有匹配链路。
- 所有行为修改必须先取得本轮 RED 证据，再写最小实现并取得 GREEN。
- 工作区已有其他修改；不整仓格式化，不回滚、覆盖或把无关改动带入本任务。

---

## File Structure

- `services/netdisk_rapid/task_store.py`: 内存 store 的 task/attempt 删除原语。
- `services/netdisk_rapid/persistent_store.py`: SQLite 同一事务中删除 task/attempt，并同步内存索引。
- `services/netdisk_rapid/task_service.py`: 删除状态和独立任务门禁。
- `services/netdisk_rapid/facade.py`: 对管理层暴露 `delete_task` 调用。
- `admin/routes_netdisk_rapid.py`: `DELETE /api/netdisk-rapid/tasks/{task_id}`。
- `services/netdisk_rapid/media_enrichment.py`: 低信息纯数字 basename 的 TMDB 前置短路。
- `frontend/src/features/rapid/types.ts`: 删除结果类型和稳定错误文案。
- `frontend/src/features/rapid/api.ts`: Rapid tasks DELETE 客户端。
- `frontend/src/features/rapid/store.ts`: 成功删除后的本地状态收敛。
- `frontend/src/features/rapid/utils.ts`: 卡片和抽屉共用的可删除判定。
- `frontend/src/features/rapid/RapidTasksPage.vue`: 卡片删除确认、busy 与 toast。
- `frontend/src/features/rapid/components/RapidTaskCard.vue`: 独立失败任务的垃圾桶按钮。
- `frontend/src/features/rapid/components/RapidTaskDetail.vue`: 抽屉删除确认和图标按钮。
- 对应 Python contract/unit 和 frontend unit/e2e 测试文件。

---

### Task 1: Store 删除原语与业务门禁

**Files:**
- Modify: `tests/unit/netdisk_rapid/test_persistent_store_contract.py`
- Modify: `tests/unit/netdisk_rapid/test_task_service_lifecycle.py`
- Modify: `services/netdisk_rapid/task_store.py`
- Modify: `services/netdisk_rapid/persistent_store.py`
- Modify: `services/netdisk_rapid/task_service.py`

**Interfaces:**
- Produces: `AsyncInMemoryNetdiskRapidStore.delete_task(task_id: str) -> None`.
- Produces: `PersistentNetdiskRapidStore.delete_task(task_id: str) -> None`.
- Produces: `NetdiskRapidTaskService.delete_task(task_id: str) -> str`.

- [x] **Step 1: 写 store 删除的失败测试**

在 `test_persistent_store_contract.py` 加入：

```python
async def test_delete_task_removes_task_and_all_attempts(store):
    await store.create_task(make_task("task-delete", status=TaskStatus.FAILED))
    await store.append_attempt(
        "task-delete",
        TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=1),
    )
    await store.append_attempt(
        "task-delete",
        TransferAttemptRecord(TransferMode.REJECT, phase="retry", run_no=2),
    )

    await store.delete_task("task-delete")

    assert await store.get_task("task-delete") is None
    assert await store.list_attempts("task-delete") == ()


async def test_persistent_delete_survives_store_reopen(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task("task-delete", status=TaskStatus.FAILED))
    await store.append_attempt(
        "task-delete",
        TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=1),
    )

    await store.delete_task("task-delete")
    reopened = PersistentNetdiskRapidStore(db_path)

    assert await reopened.get_task("task-delete") is None
    assert await reopened.list_attempts("task-delete") == ()
```

- [x] **Step 2: 写 service 门禁的失败测试**

在 `test_task_service_lifecycle.py` 加入独立 `failed` 成功、`pending/success` 拒绝、`batch_id` 和 `parent_task_id` 拒绝、missing 拒绝的测试：

```python
async def test_delete_task_allows_only_standalone_failed_task():
    svc, store, _worker = await service()
    receipt = await svc.submit_openlist_path(
        path="/failed.mkv", target_cid="0", target_type="115_normal"
    )
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED))

    deleted_task_id = await svc.delete_task(receipt.task_id)

    assert deleted_task_id == receipt.task_id
    assert await store.get_task(receipt.task_id) is None


@pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.SUCCESS])
async def test_delete_task_rejects_non_failed_status(status):
    svc, store, _worker = await service()
    receipt = await svc.submit_openlist_path(
        path="/kept.mkv", target_cid="0", target_type="115_normal"
    )
    await store.update_task(receipt.task_id, TransferTaskPatch(status=status))

    with pytest.raises(NetdiskRapidError) as exc:
        await svc.delete_task(receipt.task_id)

    assert exc.value.code == "TASK_DELETE_NOT_ALLOWED"
    assert await store.get_task(receipt.task_id) is not None
```

关联任务测试用 `dataclasses.replace(record, batch_id="batch-1")` 和 `parent_task_id="parent-1"` 分别建立记录，断言稳定错误码且原记录保留。missing 断言 `TASK_NOT_FOUND`。

- [x] **Step 3: 运行 Task 1 RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py
```

Expected: FAIL with `AttributeError: ... delete_task`.

- [x] **Step 4: 实现 store 原语**

`task_store.py` 在 `get_task` 后增加：

```python
async def delete_task(self, task_id: str) -> None:
    self._require_task(task_id)
    self._tasks.pop(task_id, None)
    self._attempts.pop(task_id, None)
```

`persistent_store.py` 使用现有 `task:{task_id}` entity lock，在同一 `BEGIN IMMEDIATE` 事务中删除两类 KV：

```python
async def delete_task(self, task_id: str) -> None:
    async with self._lock_for(f"task:{task_id}"):
        current = await self.get_task(task_id)
        if current is None:
            raise KeyError(task_id)
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await conn.execute(
                "DELETE FROM netdisk_rapid_kv WHERE kind = ? AND key = ?",
                ("task", task_id),
            )
            await conn.execute(
                "DELETE FROM netdisk_rapid_kv WHERE kind = ?",
                (f"attempt:{task_id}",),
            )
            await conn.commit()
        self._tasks.pop(task_id, None)
        self._attempts.pop(task_id, None)
```

- [x] **Step 5: 实现 service 门禁**

`task_service.py` 在列表操作附近增加：

```python
async def delete_task(self, task_id: str) -> str:
    record = await self._task_or_raise(task_id)
    if record.status is not TaskStatus.FAILED:
        raise NetdiskRapidError(
            "TASK_DELETE_NOT_ALLOWED",
            f"task status is not deletable: {record.status.value}",
        )
    if record.batch_id is not None or record.parent_task_id is not None:
        raise NetdiskRapidError(
            "TASK_DELETE_NOT_ALLOWED",
            "batch-linked task cannot be deleted independently",
        )
    try:
        await self.store.delete_task(task_id)
    except KeyError as exc:
        raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}") from exc
    self._clear_cancel(task_id)
    return task_id
```

- [x] **Step 6: 运行 Task 1 GREEN**

Run Step 3 command. Expected: selected tests PASS.

---

### Task 2: Facade 和管理 DELETE API

**Files:**
- Modify: `tests/contract/test_netdisk_rapid_admin_api_contract.py`
- Modify: `tests/contract/test_netdisk_rapid_not_found_status_contract.py`
- Modify: `services/netdisk_rapid/facade.py`
- Modify: `admin/routes_netdisk_rapid.py`

**Interfaces:**
- Consumes: `NetdiskRapidTaskService.delete_task(task_id: str) -> str`.
- Produces: `NetdiskRapidFacade.delete_task(task_id: str) -> str`.
- Produces: `DELETE /api/netdisk-rapid/tasks/{task_id}` with `{task_id, deleted}` envelope data.

- [x] **Step 1: 写 DELETE route RED contract**

扩展 `FakeFacade` 的 `deleted`/`delete_error` 并加入：

```python
def test_delete_task_route_skips_enabled_gate_when_facade_is_available() -> None:
    facade = FakeFacade()
    with _client(enabled=False, facade=facade) as client:
        response = client.delete("/api/netdisk-rapid/tasks/task-2")

    assert response.status_code == 200
    assert response.json()["data"] == {"task_id": "task-2", "deleted": True}
    assert facade.deleted == ["task-2"]


def test_delete_task_route_preserves_not_allowed_error() -> None:
    facade = FakeFacade()
    facade.delete_error = NetdiskRapidError(
        "TASK_DELETE_NOT_ALLOWED", "task status is not deletable: success"
    )
    with _client(enabled=True, facade=facade) as client:
        response = client.delete("/api/netdisk-rapid/tasks/task-1")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "TASK_DELETE_NOT_ALLOWED"
```

在 not-found contract 增加 facade method 和 `DELETE` 返回 `404/TASK_NOT_FOUND` 的断言。

- [x] **Step 2: 运行 Task 2 RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_admin_api_contract.py tests/contract/test_netdisk_rapid_not_found_status_contract.py
```

Expected: FAIL because DELETE route and facade method are absent.

- [x] **Step 3: 实现 facade 与 route**

`facade.py`:

```python
async def delete_task(self, task_id: str) -> str:
    return await self.task_service.delete_task(task_id)
```

`routes_netdisk_rapid.py`:

```python
@router.delete("/tasks/{task_id}")
async def delete_task(request: Request, task_id: str):
    try:
        deleted_task_id = await _facade(request).delete_task(task_id)
        return success_response(_data({"task_id": deleted_task_id, "deleted": True}))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)
```

路由不检查 `_is_enabled()`，但要求 runtime facade 已存在，并保留 router 级管理员依赖。标准启动流程在 Rapid 禁用时不创建 runtime，因此禁用态不在本任务的可删除保证内。

- [x] **Step 4: 运行 Task 2 GREEN**

Run Step 2 command. Expected: selected contract tests PASS.

---

### Task 3: 低信息纯数字文件名短路

**Files:**
- Modify: `tests/unit/test_netdisk_rapid_media_enrichment.py`
- Modify: `services/netdisk_rapid/media_enrichment.py`

**Interfaces:**
- Consumes: `integrations.tmdb_match.parse_title_year_from_filename` and `has_tv_hints`.
- Produces: `_is_low_information_numeric_name(basename: str) -> bool`.

- [x] **Step 1: 写纯数字短路 RED**

```python
@pytest.mark.parametrize("name", ["83 4K.mkv", "84.2160p.mkv"])
async def test_low_information_numeric_name_skips_tmdb(name, monkeypatch):
    async def _fail_guess(*args, **kwargs):
        raise AssertionError("低信息纯数字文件名不应触发 TMDB")

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _fail_guess)

    info = (await me.resolve_media_infos([name]))[name]

    assert info == me._UNMATCHED_FILE
```

再添加保留信号的测试，mock guess 记录调用，对 `1917.2019.mkv`、`3.Body.Problem.S01E01.mkv`、`tmdb-872585.mkv` 断言各调用一次。

- [x] **Step 2: 运行 Task 3 RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_netdisk_rapid_media_enrichment.py
```

Expected: `83 4K.mkv` / `84.2160p.mkv` invoke the failing TMDB mock.

- [x] **Step 3: 实现保守短路**

```python
from integrations.tmdb_match import (
    fetch_tmdb_detail,
    guess_tmdb_from_filename,
    has_tv_hints,
    parse_title_year_from_filename,
)


def _is_low_information_numeric_name(basename: str) -> bool:
    title, year, season = parse_title_year_from_filename(basename)
    if year is not None or season is not None or has_tv_hints(basename):
        return False
    return bool(title) and title.isdecimal()
```

`_resolve_one()` 在视频扩展名检查后立即返回：

```python
if _is_low_information_numeric_name(basename):
    return _UNMATCHED_FILE
```

- [x] **Step 4: 运行 Task 3 GREEN**

Run Step 2 command. Expected: all media enrichment tests PASS.

---

### Task 4: Frontend API 与 Pinia 状态收敛

**Files:**
- Modify: `frontend/tests/unit/features/rapid/api.test.ts`
- Modify: `frontend/tests/unit/features/rapid/store.test.ts`
- Modify: `frontend/src/features/rapid/types.ts`
- Modify: `frontend/src/features/rapid/api.ts`
- Modify: `frontend/src/features/rapid/store.ts`
- Modify: `frontend/src/features/rapid/utils.ts`
- Modify: `frontend/tests/unit/features/rapid/utils.test.ts`

**Interfaces:**
- Produces: `RapidTaskDeleteResult { task_id: string; deleted: true }`.
- Produces: `RapidApi.tasks.delete(taskId: string) -> Promise<RapidTaskDeleteResult>`.
- Produces: `useRapidStore().deleteTask(taskId: string) -> Promise<void>`.
- Produces: `canDeleteTask(task: RapidTaskView | null | undefined) -> boolean`.

- [x] **Step 1: 写 frontend API RED**

```ts
it('tasks.delete 请求 DELETE 端点并解包结果', async () => {
  const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
    jsonResponse({ success: true, data: { task_id: 'task 1', deleted: true } }),
  )
  const { api, unmount } = withRapidApi(fetchMock)

  await expect(api.tasks.delete('task 1')).resolves.toEqual({
    task_id: 'task 1',
    deleted: true,
  })
  expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/tasks/task%201')
  expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: 'DELETE' })
  unmount()
})
```

- [x] **Step 2: 写 store 与判定 RED**

在 mock API 增加 `tasksDelete`。添加成功测试：列表包含 `t1/t2`，media 包含 `t1`，drawer 打开 `t1`，API 成功后断言 `t1` 从三处移除且 drawer 关闭。添加 API reject 测试：断言列表、media 和 drawer 全部保留。

`utils.test.ts` 加入：

```ts
expect(canDeleteTask(makeTask({ status: 'failed' }))).toBe(true)
expect(canDeleteTask(makeTask({ status: 'success' }))).toBe(false)
expect(canDeleteTask(makeTask({ status: 'failed', batch_id: 'batch-1' }))).toBe(false)
expect(canDeleteTask(makeTask({ status: 'failed', parent_task_id: 'parent-1' }))).toBe(false)
```

- [x] **Step 3: 运行 Task 4 RED**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/api.test.ts tests/unit/features/rapid/store.test.ts tests/unit/features/rapid/utils.test.ts
```

Expected: type/runtime failures because delete API, store action and predicate are absent.

- [x] **Step 4: 实现 types/API/store/utils**

`types.ts`:

```ts
export interface RapidTaskDeleteResult {
  task_id: string
  deleted: true
}
```

同时增加 `TASK_DELETE_NOT_ALLOWED: '只能删除独立失败任务'`。`api.ts` 调用 `api.del()` 并解包 `RapidTaskDeleteResult`。

`utils.ts`:

```ts
export function canDeleteTask(task: RapidTaskView | null | undefined): boolean {
  return !!task && task.status === 'failed' && !task.batch_id && !task.parent_task_id
}
```

`store.ts`:

```ts
async function deleteTask(taskId: string): Promise<void> {
  await api.tasks.delete(taskId)
  list.items = list.items.filter((task) => task.task_id !== taskId)
  const nextMedia = { ...media.value }
  delete nextMedia[taskId]
  media.value = nextMedia
  _mediaRequested.delete(taskId)
  if (drawer.taskId === taskId) closeDrawer()
  recomputeVisible()
  if (!hasRunning()) stopRealtime()
}
```

- [x] **Step 5: 运行 Task 4 GREEN**

Run Step 3 command. Expected: selected Vitest tests PASS.

---

### Task 5: 卡片/抽屉删除交互与端到端验证

**Files:**
- Modify: `frontend/tests/e2e/rapid.spec.ts`
- Modify: `frontend/src/features/rapid/RapidTasksPage.vue`
- Modify: `frontend/src/features/rapid/components/RapidTaskCard.vue`
- Modify: `frontend/src/features/rapid/components/RapidTaskDetail.vue`

**Interfaces:**
- Consumes: `canDeleteTask()` and `store.deleteTask()` from Task 4.
- Produces: card emit `delete(taskId: string)` and two confirmed delete entry points.

- [x] **Step 1: 写 E2E RED**

在 Rapid fixture 增加一个 `batch_id=null,parent_task_id=null,status=failed` 的 `task-deletable`，route mock 记录 DELETE 调用。断言：

```ts
const standaloneFailed = page.locator('.rapid-task-card', { hasText: 'DeleteMe.mkv' })
const batchFailed = page.locator('.rapid-task-card', { hasText: 'Failed.mkv' })
await expect(standaloneFailed.getByRole('button', { name: '删除失败任务' })).toBeVisible()
await expect(batchFailed.getByRole('button', { name: '删除失败任务' })).toHaveCount(0)

await standaloneFailed.getByRole('button', { name: '删除失败任务' }).click()
await expect(page.getByText('只删除本地失败记录，不会删除网盘文件')).toBeVisible()
await page.getByRole('button', { name: '删除记录', exact: true }).click()
await expect.poll(() => deleteCalls).toContain('task-deletable')
await expect(standaloneFailed).toHaveCount(0)
```

再打开一个独立失败任务抽屉，断言抽屉 footer 有同名按钮，删除成功后 drawer 关闭。

- [x] **Step 2: 运行 Task 5 RED**

Run:

```bash
cd frontend && pnpm test:e2e tests/e2e/rapid.spec.ts --project=chromium
```

Expected: FAIL because delete controls do not exist.

- [x] **Step 3: 实现 card/page 交互**

`RapidTaskCard.vue` 导入 `canDeleteTask`，增加 `delete` emit 和计算属性，在已有 `@click.stop` action 区增加：

```vue
<button
  v-if="showDelete"
  type="button"
  class="btn btn-danger btn-icon btn-xs"
  :disabled="busy"
  aria-label="删除失败任务"
  title="删除本地失败记录"
  @click="emit('delete', task.task_id)"
>
  <Icon name="trash" :size="14" />
</button>
```

`RapidTasksPage.vue` 用 `useConfirm()` 执行二次确认，用 reactive `Set` 跟踪正在删除的 task ID，成功调用 `store.deleteTask()` 并 toast，失败只 toast error。

- [x] **Step 4: 实现 drawer 交互**

`RapidTaskDetail.vue` 共用 `canDeleteTask(task.value)`，`onDelete()` 确认文案为“只删除本地失败记录，不会删除网盘文件”，`okText` 为“删除记录”、`danger=true`。footer 使用 `Icon name="trash"` 的紧凑图标按钮。

- [x] **Step 5: 运行 Task 5 GREEN**

Run Step 2 command. Expected: Rapid Playwright spec PASS on Chromium.

---

### Task 6: 定向回归、静态检查与清理

**Files:**
- Verify all files changed in Tasks 1-5.

- [x] **Step 1: 运行完整 Rapid 后端定向回归**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid tests/unit/test_netdisk_rapid_media_enrichment.py tests/contract/test_netdisk_rapid_admin_api_contract.py tests/contract/test_netdisk_rapid_not_found_status_contract.py tests/contract/test_netdisk_rapid_media_resolve_contract.py
```

Expected: PASS.

- [x] **Step 2: 运行 frontend 定向单测、typecheck 与 E2E**

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/api.test.ts tests/unit/features/rapid/store.test.ts tests/unit/features/rapid/utils.test.ts && pnpm typecheck && pnpm test:e2e tests/e2e/rapid.spec.ts --project=chromium
```

Expected: PASS.

- [x] **Step 3: 运行修改文件 lint/format 检查**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/netdisk_rapid/task_store.py services/netdisk_rapid/persistent_store.py services/netdisk_rapid/task_service.py services/netdisk_rapid/facade.py services/netdisk_rapid/media_enrichment.py admin/routes_netdisk_rapid.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py tests/unit/test_netdisk_rapid_media_enrichment.py tests/contract/test_netdisk_rapid_admin_api_contract.py tests/contract/test_netdisk_rapid_not_found_status_contract.py
```

Expected: PASS.

- [x] **Step 4: 检查 diff 并清理测试产物**

```bash
git diff --check && npm run clean && git status --short
```

Expected: no whitespace errors; no newly generated cache/transient files; pre-existing unrelated modifications remain untouched.
