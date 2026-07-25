# Rapid Live Progress and Key History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让秒传活跃任务的卡片与详情持续显示最新进度，彻底删除技术详情，并把全部内部尝试压缩成最多四条用户可读的关键进展。

**Architecture:** 保留统一 WebSocket 作为低延迟通道，同时让 Rapid store 对活跃任务固定执行两秒校准轮询，从而覆盖开发代理错误和业务事件静默。尝试记录继续由后端完整保存，前端通过纯函数派生精简业务节点，详情组件只消费派生结果，不再渲染原始技术字段。

**Tech Stack:** Vue 3、Pinia、TypeScript、Vite、Vitest、Playwright、CSS、Python 3.12/FastAPI WebSocket 回归测试。

## Global Constraints

- 不新增生产依赖，不修改数据库 schema，不触发确认、重试、取消或真实上传。
- 所有行为修改必须先取得本轮 RED 证据，再写最小实现并取得 GREEN。
- WebSocket 继续作为低延迟主通道；轮询仅校准当前列表中的活跃任务，间隔固定为 `2000 ms`。
- 卡片与详情必须由同一个 `RapidTaskView` 更新路径同步变化。
- 页面中完全删除“技术详情”、原始枚举、原始错误码、运行次数和三组内部模式说明。
- “关键进展”最多四条；不修改后端 attempts 存储或 API 合同。
- 不回滚或覆盖工作区中用户已有改动；每次提交只包含当前任务列出的文件。

---

## File Structure

- `frontend/src/features/rapid/store.ts`：Rapid 列表、详情和实时刷新生命周期；负责 WebSocket 与校准轮询汇合。
- `frontend/src/features/rapid/utils.ts`：把原始 attempts 映射为最多四条关键进展的纯函数，并维护用户错误文案。
- `frontend/src/features/rapid/components/RapidTaskCard.vue`：任务卡片；展示与 store 同步的进度，并隐藏未确定的 `reject` 传输方式。
- `frontend/src/features/rapid/components/RapidTaskDetail.vue`：详情信息架构；只渲染摘要、基础信息、错误、关键进展和操作。
- `frontend/src/features/rapid/rapid.css`：关键进展样式；删除不再使用的技术详情样式。
- `frontend/vite.config.ts`：开发环境 `/ws` WebSocket 代理。
- `frontend/tests/unit/features/rapid/store.test.ts`：健康但静默的 WebSocket、卡片/详情同步和 attempts 请求频率回归。
- `frontend/tests/unit/features/rapid/utils.test.ts`：关键进展过滤、合并、去重和上限回归。
- `frontend/tests/unit/vite-proxy.test.ts`：Vite `/ws` 代理静态合同。
- `frontend/tests/e2e/rapid-attempts.spec.ts`：用户可见详情精简和无 WebSocket 事件时的实时进度回归。

---

### Task 1: 活跃任务校准轮询与开发 WebSocket 代理

**Files:**
- Modify: `frontend/tests/unit/features/rapid/store.test.ts`
- Modify: `frontend/tests/unit/vite-proxy.test.ts`
- Modify: `frontend/src/features/rapid/store.ts`
- Modify: `frontend/vite.config.ts`

**Interfaces:**
- Consumes: `useWebSocket().subscribe(channel, handler)`、`RapidApi.tasks.get(taskId)`、`isRunningTask(status)`。
- Produces: `startRealtime()` 同时启动 WebSocket 与唯一的两秒轮询；`patchTask()` 只在结果上下文变化时刷新 attempts。

- [ ] **Step 1: 写健康 WebSocket 仍校准的失败测试**

在 `frontend/tests/unit/features/rapid/store.test.ts` 的 `WebSocket streaming` 或 `fallback polling` 区域加入：

```ts
it('WS 健康但业务事件静默时仍每 2s 校准活跃任务', async () => {
  const initial = makeTask({
    task_id: 't1',
    status: 'hashing',
    progress_bytes: 50_331_648,
    total_bytes: 2_111_126_885,
  })
  currentMockApi.mocks.tasksList.mockResolvedValue(makePage([initial]))
  currentMockApi.mocks.tasksGet.mockResolvedValue({
    ...initial,
    progress_bytes: 1_073_741_824,
    updated_at: '2026-01-01T00:00:02Z',
  })

  const store = await getStore()
  await store.loadTasks()
  expect(_wsState.degraded).toBe(false)

  await vi.advanceTimersByTimeAsync(2000)

  expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')
  expect(store.list.items[0].progress_bytes).toBe(1_073_741_824)
  store.dispose()
})
```

把现有依赖 `_wsState.degraded = true` 的轮询测试改名为“活跃任务每 2s 校准”，并移除降级状态作为启动前提；保留 API 失败后下一周期继续、终态停止和手动停止定时器的原有断言。

- [ ] **Step 2: 写卡片数据与详情数据同步、进度轮询不重复拉 attempts 的失败测试**

继续加入：

```ts
it('校准进度同时更新列表和当前详情且不重复加载 attempts', async () => {
  const initial = makeTask({
    task_id: 't1',
    status: 'hashing',
    progress_bytes: 50_331_648,
    total_bytes: 2_111_126_885,
  })
  currentMockApi.mocks.tasksList.mockResolvedValue(makePage([initial]))
  currentMockApi.mocks.tasksAttempts.mockResolvedValue([
    makeAttempt({ phase: 'source_metadata_bridge' }),
  ])
  currentMockApi.mocks.tasksGet.mockResolvedValue({
    ...initial,
    progress_bytes: 1_073_741_824,
    updated_at: '2026-01-01T00:00:02Z',
  })

  const store = await getStore()
  await store.loadTasks()
  await store.openTask(initial)
  await vi.waitFor(() => expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(1))

  await vi.advanceTimersByTimeAsync(2000)

  expect(store.list.items[0].progress_bytes).toBe(1_073_741_824)
  expect(store.drawer.task?.progress_bytes).toBe(1_073_741_824)
  expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(1)
  store.dispose()
})
```

该测试应因当前健康 WebSocket 不启动轮询而先失败；即使单独手动启动轮询，当前 `patchTask()` 也会多拉一次 attempts。

- [ ] **Step 3: 写全部终态后同时停止 WebSocket 和轮询的失败测试**

加入：

```ts
it('校准发现全部任务终结后停止 WebSocket 和轮询', async () => {
  const initial = makeTask({ task_id: 't1', status: 'hashing' })
  currentMockApi.mocks.tasksList.mockResolvedValue(makePage([initial]))
  currentMockApi.mocks.tasksGet.mockResolvedValue(
    makeTask({ task_id: 't1', status: 'success', progress_bytes: 1000 }),
  )

  const store = await getStore()
  await store.loadTasks()
  await vi.advanceTimersByTimeAsync(2000)

  expect(_wsUnsubscribeCalls).toContain('rapid.tasks')
  currentMockApi.mocks.tasksGet.mockClear()
  await vi.advanceTimersByTimeAsync(4000)
  expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()
  store.dispose()
})
```

- [ ] **Step 4: 写 Vite `/ws` 代理失败测试**

在 `frontend/tests/unit/vite-proxy.test.ts` 加入：

```ts
it('proxies the application websocket endpoint to the backend', () => {
  const source = readFileSync(join(process.cwd(), 'vite.config.ts'), 'utf-8')

  expect(source).toMatch(
    /'\/ws':\s*\{\s*target:\s*BACKEND,\s*changeOrigin:\s*true,\s*ws:\s*true\s*\}/s,
  )
})
```

- [ ] **Step 5: 运行 Task 1 RED**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/store.test.ts tests/unit/vite-proxy.test.ts
```

Expected: FAIL；健康 WebSocket 场景下 `tasks.get()` 未调用、终态未退订，且 `vite.config.ts` 缺少 `/ws` 代理。

- [ ] **Step 6: 实现唯一校准轮询和 attempts 变化检测**

在 `frontend/src/features/rapid/store.ts`：

1. 删除 Rapid store 对 `_wsDegradedOff` 的依赖；其他模块的 `useWebSocket` 降级能力保持不变。
2. `startRealtime()` 每次确认存在活跃任务时同时调用幂等的 `startPolling()`。
3. WebSocket 或轮询发现所有任务终结时调用 `stopRealtime()`，同时退订和清理定时器。
4. 用任务结果上下文判断是否需要刷新 attempts。

目标实现结构：

```ts
function attemptContextChanged(previous: RapidTaskView, fresh: RapidTaskView): boolean {
  return (
    previous.status !== fresh.status ||
    previous.transfer_mode !== fresh.transfer_mode ||
    previous.material_mode !== fresh.material_mode ||
    previous.source_stage !== fresh.source_stage ||
    previous.error_code !== fresh.error_code ||
    previous.error_message !== fresh.error_message ||
    previous.pending_reason !== fresh.pending_reason
  )
}

function startRealtime(): void {
  if (_wsOff == null) {
    _wsOff = ws.subscribe(RAPID_TASKS_CHANNEL, _onWsEvent)
  }
  if (hasRunning()) startPolling()
}

function _onWsEvent(evt: WSEvent): void {
  const task = (evt.data?.task ?? null) as RapidTaskView | null
  if (task == null) return
  patchTask(task)
  recomputeVisible()
  if (!hasRunning()) stopRealtime()
}

function patchTask(fresh: RapidTaskView | undefined): void {
  if (!fresh) return
  const previousDrawerTask = drawer.taskId === fresh.task_id ? drawer.task : null
  const idx = list.items.findIndex((task) => task.task_id === fresh.task_id)
  if (idx >= 0) list.items[idx] = fresh
  if (drawer.taskId === fresh.task_id) {
    drawer.task = fresh
    if (previousDrawerTask && attemptContextChanged(previousDrawerTask, fresh)) {
      void loadAttempts(fresh.task_id)
    }
  }
}
```

`pollRunning()` 完成后使用：

```ts
recomputeVisible()
if (!hasRunning()) stopRealtime()
```

- [ ] **Step 7: 实现 Vite WebSocket 代理**

在 `frontend/vite.config.ts` 的 `server.proxy` 首部加入：

```ts
'/ws': { target: BACKEND, changeOrigin: true, ws: true },
```

不要修改其它代理路径或生产构建配置。

- [ ] **Step 8: 运行 Task 1 GREEN**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/store.test.ts tests/unit/vite-proxy.test.ts
```

Expected: PASS，且无未处理 Promise、console error 或悬挂定时器。

- [ ] **Step 9: 提交 Task 1**

```bash
git add frontend/src/features/rapid/store.ts frontend/vite.config.ts frontend/tests/unit/features/rapid/store.test.ts frontend/tests/unit/vite-proxy.test.ts && git commit -m "fix(rapid): keep active task progress synchronized"
```

---

### Task 2: 最多四条关键进展与详情去技术化

**Files:**
- Modify: `frontend/tests/unit/features/rapid/utils.test.ts`
- Modify: `frontend/tests/e2e/rapid-attempts.spec.ts`
- Modify: `frontend/src/features/rapid/utils.ts`
- Modify: `frontend/src/features/rapid/components/RapidTaskCard.vue`
- Modify: `frontend/src/features/rapid/components/RapidTaskDetail.vue`
- Modify: `frontend/src/features/rapid/rapid.css`

**Interfaces:**
- Produces: `keyProgressItems(attempts: RapidAttemptView[], task: RapidTaskView): RapidKeyProgressItem[]`。
- `RapidKeyProgressItem`: `{ key: string; label: string; tone: 'default' | 'waiting' | 'error' }`。
- Consumes: `userFacingError(code, message)`、现有 `drawer.attempts` 和 `drawer.task`。

- [ ] **Step 1: 为真实冗余轨迹写关键进展 RED 测试**

在 `frontend/tests/unit/features/rapid/utils.test.ts` 导入 `RapidAttemptView` 和 `keyProgressItems`，增加辅助函数：

```ts
function makeAttempt(overrides: Partial<RapidAttemptView> = {}): RapidAttemptView {
  return {
    transfer_mode: 'reject',
    phase: 'submit',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-07-25T00:00:00Z',
    ...overrides,
  }
}
```

增加与运行时旧任务一致的测试：

```ts
it('把重启和内部阶段压缩成最多四条关键进展', () => {
  const attempts = [
    makeAttempt({ phase: 'submit', run_no: 1 }),
    makeAttempt({ phase: 'resume', run_no: 2 }),
    makeAttempt({ phase: 'resume', run_no: 3 }),
    makeAttempt({ phase: 'source_metadata_bridge', transfer_mode: 'metadata_bridge', run_no: 2 }),
    makeAttempt({ phase: 'preflight_range', transfer_mode: 'metadata_bridge', run_no: 2 }),
    makeAttempt({
      phase: 'target_rapid_init',
      transfer_mode: 'target_hash_rapid',
      error_code: 'TARGET_RAPID_MISS',
      error_message: 'target rapid miss',
      run_no: 2,
    }),
    makeAttempt({ phase: 'direct_link_only', transfer_mode: 'direct_link_only', run_no: 2 }),
    makeAttempt({
      phase: 'await_confirmation',
      reason: 'await_confirmation.upload_fallback',
      run_no: 2,
    }),
    makeAttempt({ phase: 'confirm', run_no: 4 }),
    makeAttempt({
      phase: 'target_rapid_init',
      error_code: 'OPENLIST_API_FAILED',
      error_message: 'object not found',
      run_no: 4,
    }),
  ]

  const items = keyProgressItems(
    attempts,
    makeTask({
      status: 'failed',
      error_code: 'OPENLIST_API_FAILED',
      error_message: 'object not found',
    }),
  )

  expect(items.map((item) => item.label)).toEqual([
    '源文件已就绪',
    '115 秒传未命中',
    '已确认真实上传',
    'OpenList 中已找不到源文件',
  ])
  expect(items).toHaveLength(4)
})
```

- [ ] **Step 2: 写隐藏内部维护事件、去重和错误文案 RED 测试**

增加：

```ts
it('不把提交、重启、直链中间态和正常清理暴露给用户', () => {
  const items = keyProgressItems(
    [
      makeAttempt({ phase: 'submit' }),
      makeAttempt({ phase: 'resume', run_no: 2 }),
      makeAttempt({ phase: 'direct_link_only' }),
      makeAttempt({ phase: 'cleanup' }),
    ],
    makeTask(),
  )

  expect(items).toEqual([])
})

it('未知英文错误不再引用已删除的技术详情', () => {
  expect(userFacingError('E_INTERNAL', 'internal upload failed')).toBe(
    '任务处理失败，请重试或检查相关配置',
  )
})
```

同步修改原有 `taskSummary()` 未知英文错误断言为同一新文案。

- [ ] **Step 3: 改写 Playwright 详情 RED 合同**

在 `frontend/tests/e2e/rapid-attempts.spec.ts` 增加与 Step 1 相同语义的 `CLUTTERED_ATTEMPTS` fixture，并把首个测试改为：

```ts
test('详情只展示最多四条关键进展且不存在技术详情', async ({ page }) => {
  // 保留现有 authAndMock、任务列表和 attempts 路由，仅让 attempts 返回 CLUTTERED_ATTEMPTS。
  // 打开 Failed.mkv 详情后执行以下断言。
  const drawer = page.locator('.drawer')
  await expect(drawer.getByText('关键进展')).toBeVisible({ timeout: 5_000 })
  await expect(drawer.locator('.rapid-key-progress-item')).toHaveCount(4)
  await expect(drawer).toContainText('源文件已就绪')
  await expect(drawer).toContainText('115 秒传未命中')
  await expect(drawer).toContainText('已确认真实上传')
  await expect(drawer).toContainText('OpenList 中已找不到源文件')
  await expect(drawer.getByText('技术详情', { exact: true })).toHaveCount(0)
  await expect(drawer.getByText('target_rapid_init', { exact: true })).toHaveCount(0)
  await expect(drawer.getByText('hybrid_hash_then_rapid', { exact: true })).toHaveCount(0)
  await expect(drawer.getByText('第 2 次', { exact: true })).toHaveCount(0)
})
```

同时调整现有 E2E：

- 重试测试保留 attempts 请求次数断言，用户文案断言改为“已尝试 115 秒传”，不再查找原始 phase。
- 取消 fixture 同时包含 `cancel` 和正常 `cleanup`，断言只显示“任务已取消”，不显示 `cleanup`。
- 等待确认测试断言“源文件已就绪”“等待确认真实上传”，并直接断言 `hybrid_hash_then_rapid` 与“技术详情”不存在。

- [ ] **Step 4: 运行 Task 2 RED**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/utils.test.ts && pnpm exec playwright test tests/e2e/rapid-attempts.spec.ts --project=chromium
```

Expected: Vitest 因 `keyProgressItems` 不存在和旧错误文案失败；Playwright 因仍显示“处理记录”“技术详情”和全部 attempts 失败。

- [ ] **Step 5: 实现关键进展纯函数**

在 `frontend/src/features/rapid/utils.ts` 增加 `RapidAttemptView` 类型导入，并实现：

```ts
export interface RapidKeyProgressItem {
  key: string
  label: string
  tone: 'default' | 'waiting' | 'error'
}

const HIDDEN_ATTEMPT_PHASES = new Set([
  'submit',
  'resume',
  'resume_cancelled',
  'resume_failed',
  'retry',
  'retry_batch',
  'direct_link_only',
])

export function keyProgressItems(
  attempts: RapidAttemptView[],
  task: RapidTaskView,
): RapidKeyProgressItem[] {
  const items: RapidKeyProgressItem[] = []
  let confirmationKind: 'upload' | 'continue' =
    task.pending_reason === 'upload_fallback' ? 'upload' : 'continue'

  const upsert = (item: RapidKeyProgressItem): void => {
    const index = items.findIndex((existing) => existing.key === item.key)
    if (index >= 0) items[index] = item
    else items.push(item)
  }
  const addError = (code: string | null, message: string | null): void => {
    const label = userFacingError(code, message)
    upsert({ key: `error:${label}`, label, tone: 'error' })
  }

  for (const attempt of attempts) {
    const phase = attempt.phase || ''
    if (HIDDEN_ATTEMPT_PHASES.has(phase)) continue

    if (['native_probe', 'source_metadata_bridge', 'preflight_range'].includes(phase)) {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else upsert({ key: 'source-ready', label: '源文件已就绪', tone: 'default' })
      continue
    }
    if (phase === 'same_provider_receive') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else upsert({ key: 'same-provider', label: '已尝试同平台转存', tone: 'default' })
      continue
    }
    if (phase === 'target_rapid_init' || phase === 'target_sign_check') {
      if (attempt.error_code === 'TARGET_RAPID_MISS') {
        upsert({ key: 'target-rapid', label: '115 秒传未命中', tone: 'waiting' })
      } else if (attempt.error_code) {
        addError(attempt.error_code, attempt.error_message)
      } else {
        upsert({ key: 'target-rapid', label: '已尝试 115 秒传', tone: 'default' })
      }
      continue
    }
    if (phase === 'await_confirmation') {
      if (String(attempt.reason || '').includes('upload_fallback')) confirmationKind = 'upload'
      upsert({
        key: 'confirmation',
        label: confirmationKind === 'upload' ? '等待确认真实上传' : '等待确认继续处理',
        tone: 'waiting',
      })
      continue
    }
    if (phase === 'confirm') {
      upsert({
        key: 'confirmation',
        label: confirmationKind === 'upload' ? '已确认真实上传' : '已确认继续处理',
        tone: 'default',
      })
      continue
    }
    if (phase === 'upload_fallback') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else {
        upsert({
          key: 'upload',
          label: task.status === 'success' ? '真实上传已完成' : '正在真实上传',
          tone: 'default',
        })
      }
      continue
    }
    if (phase === 'cancel' || phase === 'cancel_batch') {
      upsert({ key: 'cancel', label: '任务已取消', tone: 'default' })
      continue
    }
    if (phase === 'cleanup') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      continue
    }
    if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
  }

  return items.slice(-4)
}
```

把 `userFacingError()` 的最终 fallback 改为：

```ts
return '任务处理失败，请重试或检查相关配置'
```

- [ ] **Step 6: 精简任务卡片和详情组件**

在 `RapidTaskCard.vue` 中仅展示已确定的传输方式：

```vue
<template v-if="task.transfer_mode && task.transfer_mode !== 'reject'">
  <span class="pip">·</span>
  <span>{{ transferModeLabel(task.transfer_mode) }}</span>
</template>
```

在 `RapidTaskDetail.vue`：

- 删除 `attemptPhaseLabel`、`materialModeLabel`、`sourceStageLabel`、`transferModeLabel` 的导入。
- 删除 `technicalRows` computed。
- 从基础 `rows` 删除“处理方式”。
- 增加：

```ts
const keyProgress = computed(() =>
  task.value ? keyProgressItems(attempts.value, task.value) : [],
)
```

- 用以下区域替换旧“处理记录”和整个 `<details class="rapid-tech-details">`：

```vue
<div v-if="keyProgress.length" class="rapid-key-progress-block">
  <div class="rapid-detail-error-title">关键进展</div>
  <ol class="rapid-key-progress-list">
    <li
      v-for="item in keyProgress"
      :key="item.key"
      class="rapid-key-progress-item"
      :class="`is-${item.tone}`"
    >
      {{ item.label }}
    </li>
  </ol>
</div>
```

不得把任何 raw attempt 字段保留在隐藏 DOM 中。

- [ ] **Step 7: 删除技术详情样式并增加关键进展样式**

在 `frontend/src/features/rapid/rapid.css` 删除整个旧 `.rapid-attempt*` 处理记录样式区和 `.rapid-tech-*` 技术详情样式区，加入：

```css
.rapid-key-progress-block {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}
.rapid-key-progress-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.rapid-key-progress-item {
  padding: 10px 12px;
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-base);
  font-weight: 600;
}
.rapid-key-progress-item.is-waiting {
  border-color: rgba(245, 158, 11, 0.3);
}
.rapid-key-progress-item.is-error {
  border-color: rgba(239, 68, 68, 0.25);
  color: var(--state-error);
}
```

- [ ] **Step 8: 运行 Task 2 GREEN**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/utils.test.ts && pnpm exec playwright test tests/e2e/rapid-attempts.spec.ts --project=chromium
```

Expected: PASS；详情 DOM 中不存在技术详情或原始枚举，关键进展不超过四条。

- [ ] **Step 9: 提交 Task 2**

```bash
git add frontend/src/features/rapid/utils.ts frontend/src/features/rapid/components/RapidTaskCard.vue frontend/src/features/rapid/components/RapidTaskDetail.vue frontend/src/features/rapid/rapid.css frontend/tests/unit/features/rapid/utils.test.ts frontend/tests/e2e/rapid-attempts.spec.ts && git commit -m "feat(rapid): replace technical attempts with key progress"
```

---

### Task 3: 浏览器级实时同步证明与完整回归

**Files:**
- Modify: `frontend/tests/e2e/rapid-attempts.spec.ts`

**Interfaces:**
- Consumes: Task 1 的固定校准轮询、Task 2 的精简详情组件。
- Produces: 无 `rapid.tasks` WebSocket 事件时卡片与详情仍同步更新的浏览器级回归证据。

- [ ] **Step 1: 写卡片和详情自动更新的 Playwright 测试**

在 `frontend/tests/e2e/rapid-attempts.spec.ts` 增加：

```ts
test('WS 静默时卡片和详情仍在两秒内同步最新进度', async ({ page }) => {
  await authAndMock(page)

  const initial = {
    ...RUNNING_TASK,
    task_id: 'task-hashing',
    source_identity: 'source:task-hashing',
    source_path: '/movies/83 4K.mkv',
    status: 'hashing',
    transfer_mode: 'reject',
    progress_bytes: 50_331_648,
    total_bytes: 2_111_126_885,
  }
  const updated = {
    ...initial,
    progress_bytes: 1_073_741_824,
    updated_at: '2026-01-01T00:02:02Z',
  }
  let taskGets = 0
  let attemptsCalls = 0

  await page.route('**/api/netdisk-rapid/tasks/task-hashing/attempts', async (route) => {
    attemptsCalls += 1
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true, data: { items: [] } }),
    })
  })
  await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
    const request = route.request()
    if (request.url().includes('/attempts')) return route.fallback()
    if (request.method() === 'GET' && /\/tasks\/task-hashing(?:\?.*)?$/.test(request.url())) {
      taskGets += 1
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: updated }),
      })
    }
    if (request.method() === 'GET') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items: [initial], next_cursor: null } }),
      })
    }
    return route.fallback()
  })

  await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
  const card = page.locator('.rapid-task-card', { hasText: '83 4K.mkv' })
  await expect(card).toContainText('48.0 MB')
  await expect(card).not.toContainText('未完成传输')
  await card.getByRole('button', { name: '详情', exact: true }).click()

  const drawer = page.locator('.drawer')
  await expect(drawer.locator('.rapid-result-progress')).toContainText('48.0 MB')
  await expect.poll(() => taskGets, { timeout: 5000 }).toBeGreaterThanOrEqual(1)
  await expect(card).toContainText('1.00 GB')
  await expect(drawer.locator('.rapid-result-progress')).toContainText('1.00 GB')
  expect(attemptsCalls).toBe(1)
})
```

该测试不模拟任何 `rapid.tasks` WebSocket 事件，明确证明校准路径有效。

- [ ] **Step 2: 运行新增 E2E**

Run:

```bash
cd frontend && pnpm exec playwright test tests/e2e/rapid-attempts.spec.ts --project=chromium
```

Expected: PASS，新增进度测试约两秒后完成，attempts 只请求一次。

- [ ] **Step 3: 运行 Rapid 前端单元回归**

Run:

```bash
cd frontend && pnpm test:unit tests/unit/features/rapid/store.test.ts tests/unit/features/rapid/utils.test.ts tests/unit/features/rapid/api.test.ts tests/unit/vite-proxy.test.ts
```

Expected: PASS。

- [ ] **Step 4: 运行前端静态检查和生产构建**

Run:

```bash
cd frontend && pnpm typecheck && pnpm build && pnpm exec eslint src/features/rapid/store.ts src/features/rapid/utils.ts src/features/rapid/components/RapidTaskCard.vue src/features/rapid/components/RapidTaskDetail.vue tests/unit/features/rapid/store.test.ts tests/unit/features/rapid/utils.test.ts tests/unit/vite-proxy.test.ts tests/e2e/rapid-attempts.spec.ts vite.config.ts --max-warnings 0 && pnpm exec prettier --check src/features/rapid/store.ts src/features/rapid/utils.ts src/features/rapid/components/RapidTaskCard.vue src/features/rapid/components/RapidTaskDetail.vue src/features/rapid/rapid.css tests/unit/features/rapid/store.test.ts tests/unit/features/rapid/utils.test.ts tests/unit/vite-proxy.test.ts tests/e2e/rapid-attempts.spec.ts vite.config.ts
```

Expected: 全部 PASS。

- [ ] **Step 5: 验证后端 WebSocket 合同未回归**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_websocket_endpoint.py
```

Expected: PASS；测试使用隔离应用，不触发运行中的真实任务。

- [ ] **Step 6: 验证当前开发服务器 `/ws` 已到达后端**

对正在运行的 Vite 端口做未登录握手探测：

```bash
curl --max-time 3 -sS -i --http1.1 -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' http://localhost:5173/ws | sed -n '1,12p'
```

Expected: 返回后端未登录握手拒绝（`403 Forbidden`），而不是像修复前一样连接保持三秒且无任何响应。若用户当前使用第二个 Vite 实例，同样探测 `http://localhost:5174/ws`。

- [ ] **Step 7: 清理与差异检查**

Run:

```bash
npm run clean && git diff --check && git status --short
```

Expected: 无新生成缓存；仅保留计划内已提交改动。

- [ ] **Step 8: 提交 Task 3**

```bash
git add frontend/tests/e2e/rapid-attempts.spec.ts && git commit -m "test(rapid): prove live progress in card and detail"
```

若 Step 1 已随 Task 2 同文件一起完成且 Task 3 没有新的未提交差异，则不创建空提交，只在最终汇报记录验证证据。
