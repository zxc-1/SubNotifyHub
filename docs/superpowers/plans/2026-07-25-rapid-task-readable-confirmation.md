# Rapid Task Readable Confirmation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让秒传任务使用中文结果与下一步说明，支持管理后台确认真实上传，并在哈希与上传期间展示真实阶段和字节进度。

**Architecture:** 复用现有 `NetdiskRapidTaskService.confirm_task()`，仅补 Admin HTTP surface 和前端调用链；展示层通过纯函数把内部状态映射为中文摘要，原始字段收进技术详情。运行时通过可选 `progress_sink` 从 usecase、material resolver 和 uploader 回传阶段及字节数，由 task runner 持久化到现有任务记录。

**Tech Stack:** Python 3.12、FastAPI、pytest、Vue 3、Pinia、TypeScript、Vitest、Playwright、CSS。

## Global Constraints

- 不新增生产依赖，不修改数据库 schema，不触发真实上传或生产数据写入。
- 保持 `/api/netdisk-rapid` 现有 envelope、管理员认证和脱敏策略。
- `awaiting_confirmation` 是未终结但暂停的状态；不得显示为普通运行阶段或终态。
- 原始枚举和英文错误只在“技术详情”主动展开后显示。
- 本次不实现 Telegram watcher 恢复、多实例锁、哈希持久化复用或临时资源租约续期。
- 所有生产代码必须先有本轮失败测试证据。

---

### Task 1: Admin 确认接口

**Files:**
- Modify: `tests/contract/test_netdisk_rapid_admin_api_contract.py`
- Modify: `admin/routes_netdisk_rapid.py`

**Interfaces:**
- Consumes: `NetdiskRapidFacade.confirm_task(task_id: str) -> RapidSubmitReceipt`
- Produces: `POST /api/netdisk-rapid/tasks/{task_id}/confirm`

- [ ] **Step 1: 写确认接口失败测试**

在 `FakeFacade` 增加调用记录和确认结果：

```python
self.confirmed: list[str] = []
self.confirm_error: NetdiskRapidError | None = None

async def confirm_task(self, task_id: str):
    self.confirmed.append(task_id)
    if self.confirm_error is not None:
        raise self.confirm_error
    return RapidSubmitReceipt(task_id, "task", "pending", datetime.now(UTC))
```

新增测试：

```python
def test_confirm_task_route_resumes_awaiting_task() -> None:
    facade = FakeFacade()
    with _client(enabled=True, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/tasks/task-2/confirm")
    assert response.status_code == 202
    assert response.json()["data"]["task_id"] == "task-2"
    assert facade.confirmed == ["task-2"]

def test_confirm_task_route_preserves_domain_error() -> None:
    facade = FakeFacade()
    facade.confirm_error = NetdiskRapidError(
        "TASK_NOT_AWAITING_CONFIRMATION",
        "task is not awaiting confirmation: failed",
    )
    with _client(enabled=True, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/tasks/task-2/confirm")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "TASK_NOT_AWAITING_CONFIRMATION"

def test_disabled_confirm_returns_stable_error() -> None:
    facade = FakeFacade()
    with _client(enabled=False, facade=facade) as client:
        response = client.post("/api/netdisk-rapid/tasks/task-2/confirm")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "NETDISK_RAPID_DISABLED"
    assert facade.confirmed == []
```

- [ ] **Step 2: 运行 RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_admin_api_contract.py -k confirm_task
```

Expected: FAIL，路由未注册，HTTP 为 `404`。

- [ ] **Step 3: 实现最小确认路由**

在 retry 与 cancel 路由附近加入：

```python
@router.post("/tasks/{task_id}/confirm")
async def confirm_task(request: Request, task_id: str):
    if not _is_enabled(request):
        return error_response("NETDISK_RAPID_DISABLED", "netdisk rapid is disabled", status_code=400)
    try:
        return success_response(_data(await _facade(request).confirm_task(task_id)), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)
```

- [ ] **Step 4: 运行 GREEN**

Run Task 1 定向测试，Expected: PASS。

---

### Task 2: 前端类型、中文语义和确认调用链

**Files:**
- Create: `frontend/tests/unit/features/rapid/utils.test.ts`
- Modify: `frontend/tests/unit/features/rapid/api.test.ts`
- Modify: `frontend/tests/unit/features/rapid/store.test.ts`
- Modify: `frontend/src/features/rapid/types.ts`
- Modify: `frontend/src/features/rapid/utils.ts`
- Modify: `frontend/src/features/rapid/api.ts`
- Modify: `frontend/src/features/rapid/store.ts`
- Modify: `frontend/src/features/rapid/RapidTasksPage.vue`

**Interfaces:**
- Produces: `tasks.confirm(taskId)`, `store.confirmTask(taskId)`, `taskSummary(task)`, `attemptPhaseLabel(value)`、各内部模式中文标签。
- Consumes: Task 1 的确认 HTTP endpoint。

- [ ] **Step 1: 写 utils/API/store 失败测试**

`utils.test.ts` 覆盖：

```ts
expect(statusMeta('awaiting_confirmation')).toEqual({ label: '等待确认', tone: 'waiting' })
expect(canConfirm('awaiting_confirmation')).toBe(true)
expect(isRunningTask('awaiting_confirmation')).toBe(true)
expect(transferModeLabel('target_hash_rapid')).toBe('115 秒传')
expect(attemptPhaseLabel('direct_link_only')).toBe('已取得源文件直链，但未创建目标文件')
expect(taskSummary(makeTask({ status: 'awaiting_confirmation', pending_reason: 'upload_fallback' }))).toMatchObject({
  result: '115 秒传未命中',
  next: '确认真实上传，或取消任务',
})
```

`api.test.ts` 覆盖 `tasks.confirm('task 1')` 请求：

```ts
expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/tasks/task%201/confirm')
```

`store.test.ts` 的 mock API 增加 `tasksConfirm`，并断言确认后依次调用 confirm、get，详情任务更新为 `pending`，尝试轨迹重新加载。

- [ ] **Step 2: 运行 RED**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/utils.test.ts tests/unit/features/rapid/api.test.ts tests/unit/features/rapid/store.test.ts
```

Expected: FAIL，缺少状态、工具函数和 confirm API/store 方法。

- [ ] **Step 3: 实现类型与纯函数**

`RapidTaskView` 增加：

```ts
pending_reason: 'oversize' | 'upload_fallback' | string | null
pending_name: string | null
```

`TaskStatus` 增加 `'awaiting_confirmation'`。`StatusMeta.tone` 增加 `'waiting'`，状态表映射为“等待确认”。实现中文模式、来源阶段、尝试阶段和摘要函数；未知值返回中性中文说明，不把原值当主文案。

- [ ] **Step 4: 实现 API/store**

`RapidApi.tasks` 增加：

```ts
confirm(taskId: string): Promise<RapidSubmitReceipt>
```

`store.confirmTask()` 调用确认接口，再拉取任务和尝试轨迹，更新列表与抽屉，并启动实时更新。

- [ ] **Step 5: 统一页面活跃状态计数**

`RapidTasksPage.vue` 使用 `isRunningTask()` 计算“进行中”计数，避免再次维护遗漏 `awaiting_confirmation` 的硬编码状态列表。

- [ ] **Step 6: 运行 GREEN**

Run Task 2 定向 Vitest，Expected: PASS。

---

### Task 3: 详情摘要、技术详情折叠和确认按钮

**Files:**
- Modify: `frontend/tests/e2e/rapid-attempts.spec.ts`
- Modify: `frontend/src/features/rapid/components/RapidTaskCard.vue`
- Modify: `frontend/src/features/rapid/components/RapidTaskDetail.vue`
- Modify: `frontend/src/features/rapid/rapid.css`

**Interfaces:**
- Consumes: Task 2 的摘要、标签、`store.confirmTask()`。
- Produces: 用户可读的等待确认详情和可操作按钮。

- [ ] **Step 1: 写 Playwright 失败测试**

新增一个 `awaiting_confirmation` fixture，字段包含：

```ts
status: 'awaiting_confirmation',
pending_reason: 'upload_fallback',
pending_name: 'Movie.mkv',
transfer_mode: 'reject',
material_mode: 'hybrid_hash_then_rapid',
source_stage: 'hybrid',
```

断言：

```ts
await expect(drawer).toContainText('115 秒传未命中')
await expect(drawer).toContainText('确认真实上传，或取消任务')
await expect(drawer.getByRole('button', { name: '确认真实上传' })).toBeVisible()
await expect(drawer).not.toContainText('hybrid_hash_then_rapid')
await drawer.getByText('技术详情').click()
await expect(drawer).toContainText('hybrid_hash_then_rapid')
```

点击确认按钮并确认对话框，断言 `POST /confirm` 被调用且出现“已确认，任务将继续处理”。

- [ ] **Step 2: 运行 RED**

Run:

```bash
cd frontend && pnpm exec playwright test tests/e2e/rapid-attempts.spec.ts --project=chromium
```

Expected: FAIL，缺少摘要、折叠区和确认按钮。

- [ ] **Step 3: 实现卡片和详情**

- 卡片使用 `transferModeLabel()`，等待确认不显示字节进度。
- 详情顶部渲染 `taskSummary()` 的“当前结果”和“下一步”。
- 常用字段只保留来源、目标、文件大小和时间。
- 处理记录使用 `attemptPhaseLabel()` 和 `translateError()`。
- `<details class="rapid-tech-details">` 内展示任务 ID、原始模式、来源阶段、错误码、英文错误和原始 attempt 字段。
- footer 在等待确认时渲染主按钮，并根据 `pending_reason` 使用“确认真实上传”或“确认继续处理”。

- [ ] **Step 4: 实现确认交互**

确认真实上传的提示文案必须包含“会消耗带宽并可能需要较长时间”。确认成功后调用 `store.confirmTask()` 并 toast：“已确认，任务将继续处理”。

- [ ] **Step 5: 增加局部样式并运行 GREEN**

仅新增摘要块、等待确认色、折叠技术详情和处理记录所需样式，不重排无关 CSS。重新运行 Task 3 Playwright，Expected: PASS。

---

### Task 4: 哈希与真实上传阶段进度

**Files:**
- Modify: `tests/unit/netdisk_rapid/test_material_resolver.py`
- Modify: `tests/unit/netdisk_rapid/test_usecase.py`
- Modify: `tests/unit/netdisk_rapid/test_task_runner.py`
- Modify: `tests/unit/netdisk_rapid/test_runtime_factory.py`
- Modify: `services/netdisk_rapid/material_resolver.py`
- Modify: `services/netdisk_rapid/usecase.py`
- Modify: `services/netdisk_rapid/task_runner.py`
- Modify: `services/netdisk_rapid/upload_fallback.py`
- Modify: `services/netdisk_rapid/runtime_factory.py`

**Interfaces:**
- Produces: 可选 `progress_sink(status, done, total)` usecase callback；resolver/uploader 使用 `(done, total)` 字节回调。
- Consumes: 现有 `TransferTaskPatch(status, progress_bytes, total_bytes)`。

- [ ] **Step 1: 写 resolver 和 runtime uploader RED 测试**

Resolver：

```python
updates = []
await resolver.resolve_from_source(..., progress_sink=lambda done, total: updates.append((done, total)))
assert updates == [(3, 6), (6, 6)]
```

Runtime uploader：使用 6 字节 reader，并把 wrapper 内的 uploader 替换为 `UploadFallbackUploader(chunk_size=3)`；断言 `_RuntimeUploadFallback.upload(..., progress_sink=...)` 报告 `[(3, 6), (6, 6)]`。

- [ ] **Step 2: 写 usecase 和 runner RED 测试**

Usecase 测试收集 `TaskStatus.PREFLIGHTING/HASHING/RAPIDING/UPLOADING`；runner fake usecase 调用 sink：

```python
await progress_sink(TaskStatus.HASHING, 3, 6)
await progress_sink(TaskStatus.HASHING, 6, 6)
await progress_sink(TaskStatus.RAPIDING, 0, 6)
```

runner store 记录更新历史，断言状态与进度补丁按顺序持久化，并且取消状态不会被后续进度覆盖。

- [ ] **Step 3: 运行 RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_material_resolver.py tests/unit/netdisk_rapid/test_usecase.py tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_runtime_factory.py
```

Expected: FAIL，现有函数不接受 `progress_sink`，runner 也不会持久化中间阶段。

- [ ] **Step 4: 实现 resolver 字节上报**

`RapidMaterialResolver.resolve_from_source()` 接受可选回调；`_hash_stream()` 每完成一个 chunk 后调用：

```python
if progress_sink is not None:
    await maybe_await(progress_sink(min(offset, size), size))
```

- [ ] **Step 5: 实现 usecase 阶段上报**

在预检、素材解析、秒传和真实上传边界调用可选 stage sink。给上传器传递字节 sink 前先检查其签名是否支持 `progress_sink`，保持 legacy uploader 兼容，并确保内部 `TypeError` 不会被误判为签名兼容问题后重试。

- [ ] **Step 6: 实现 runtime uploader 透传**

`UploadFallback` protocol、`DisabledUploadFallback` 和 `_RuntimeUploadFallback.upload()` 接受可选 `progress_sink`；runtime wrapper 将它原样传给 `UploadFallbackUploader.upload()`。

- [ ] **Step 7: 实现 runner 持久化**

runner 创建异步 sink：读取最新任务，若已 `cancel_requested/cancelled` 则忽略；否则把 done/total 转成非负整数并限制到总量，再更新 status、progress 和 total。相同状态及数值不重复写入。

- [ ] **Step 8: 运行 GREEN**

Run Task 4 定向 pytest，Expected: PASS。

---

### Task 5: 集成验证与清理

**Files:**
- Verify all modified files

**Interfaces:**
- Consumes: Tasks 1-4 的完整行为。
- Produces: 可交付的验证证据和干净工作树临时产物状态。

- [ ] **Step 1: 后端定向回归**

```bash
npm run test:clean -- tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_material_resolver.py tests/unit/netdisk_rapid/test_usecase.py tests/unit/netdisk_rapid/test_runtime_factory.py
```

Expected: PASS。

- [ ] **Step 2: 前端单测、E2E、类型检查和构建**

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/utils.test.ts tests/unit/features/rapid/api.test.ts tests/unit/features/rapid/store.test.ts && pnpm exec playwright test tests/e2e/rapid.spec.ts tests/e2e/rapid-attempts.spec.ts --project=chromium && pnpm typecheck && pnpm build
```

Expected: PASS。

- [ ] **Step 3: Lint 和差异检查**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache admin/routes_netdisk_rapid.py services/netdisk_rapid tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/netdisk_rapid && cd frontend && pnpm lint
```

随后在仓库根目录运行：

```bash
git diff --check && npm run clean && git status --short
```

Expected: 无 whitespace 错误、无新缓存目录；仅保留本次源码、测试和文档改动。

- [ ] **Step 4: 手工审阅边界**

确认没有修改运行时数据库、没有触发当前任务真实上传、没有新增依赖、没有把凭据或直链写入日志/测试快照。
