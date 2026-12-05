// tests/unit/features/crawler/task-card-grid.test.ts —— 任务卡片墙：标题 / 筛选 / 搜索 / 选择模式与批量条 / 空态 / 分页
// 用真实 store（只 mock API 与副作用），筛选与分页逻辑走 store 本身。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
const confirmMock = vi.fn().mockResolvedValue(true)
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: confirmMock }) }))
// 去掉防抖：输入同步写回 store（真实实现是 300ms 防抖，这里只验证接线）
vi.mock('@/composables/useDebouncedSync', async () => {
  const { ref, watch } = await import('vue')
  return {
    useDebouncedSync: (read: () => string, write: (v: string) => void) => {
      const model = ref(read())
      watch(model, (v) => write(v), { flush: 'sync' })
      return { model, flush: () => write(model.value) }
    },
  }
})
vi.mock('@/stores/app', () => ({ useAppStore: () => ({ markSynced: vi.fn(), onRefresh: vi.fn(() => vi.fn()) }) }))
const wsState = reactive({ connected: true, degraded: false })
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({ state: wsState, subscribe: vi.fn(() => vi.fn()), onDegradedChange: vi.fn(() => vi.fn()) }),
}))

const mockApi = {
  tasks: { list: vi.fn(), upsert: vi.fn(), remove: vi.fn(), toggle: vi.fn(), run: vi.fn() },
  posters: { list: vi.fn(), refresh: vi.fn(), sections: vi.fn(), clearCache: vi.fn() },
  dash: { get: vi.fn(), live: vi.fn().mockResolvedValue({ live_run: null, queued: 0 }) },
  stats: { sectionStock: vi.fn() },
  settings: { load: vi.fn(), save: vi.fn() },
  meta: vi.fn(),
  imports: { active: vi.fn() },
}
vi.mock('@/features/crawler/api', () => ({ useCrawlerApi: () => mockApi, IMPORT_TIMEOUT_MS: 1 }))

const { useCrawlerStore } = await import('@/features/crawler/store')
const { useTaskActions } = await import('@/features/crawler/useTaskActions')
const TaskCardGrid = (await import('@/features/crawler/components/tasks/TaskCardGrid.vue')).default
const { ApiError, TimeoutError } = await import('@/api/errors')

function mk(id: string, over: Record<string, unknown> = {}) {
  return {
    id,
    name: `任务${id}`,
    enabled: true,
    sources: ['sehuatang'],
    sections: ['亚洲有码'],
    keywords: [],
    freq: 'daily',
    lastRun: Date.now() - 60_000,
    lastOk: true,
    lastCount: 3,
    healthStatus: 'success',
    runStatus: 'success',
    spark: [1, 2, 3],
    ...over,
  }
}

function setup(items: ReturnType<typeof mk>[]) {
  const store = useCrawlerStore()
  store.tasks.items = items as never
  const w = mount(TaskCardGrid, { props: { live: null }, global: { stubs: { Icon: true } } })
  return { store, w }
}

describe('TaskCardGrid', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mockApi.tasks.run.mockResolvedValue({ got: 2 })
    mockApi.tasks.remove.mockResolvedValue({ ok: true })
    mockApi.tasks.toggle.mockResolvedValue({ ok: true })
  })

  it('标题是 h2「任务」（e2e 依赖），计数为全部任务数', () => {
    const { w } = setup([mk('a'), mk('b')])
    expect(w.get('h2').text()).toBe('任务')
    expect(w.get('[data-test="tasks-count"]').text()).toBe('2')
    expect(w.findAll('[data-test="task-card"]')).toHaveLength(2)
  })

  it('状态分段走 store 的 filterStatus', async () => {
    const { store, w } = setup([mk('a'), mk('b', { healthStatus: 'failed', runStatus: 'failed', lastOk: false })])
    await w.get('[data-test="tasks-filter"] button[data-value="failed"]').trigger('click')
    expect(store.tasks.filterStatus).toBe('failed')
    expect(w.findAll('[data-test="task-card"]')).toHaveLength(1)
  })

  it('搜索框（#tasksSearch）按名称过滤；过滤后为空给「没有匹配的任务」', async () => {
    const { w } = setup([mk('a'), mk('b')])
    await w.get('#tasksSearch').setValue('任务b')
    expect(w.findAll('[data-test="task-card"]')).toHaveLength(1)
    await w.get('#tasksSearch').setValue('不存在')
    expect(w.text()).toContain('没有匹配的任务')
  })

  it('一个任务都没有时提示新建', () => {
    const { w } = setup([])
    expect(w.text()).toContain('还没有任务')
  })

  it('选择模式：出现批量条（#bulkBar），可全选，批量运行并提示', async () => {
    const { store, w } = setup([mk('a'), mk('b')])
    expect(w.find('#bulkBar').exists()).toBe(false)
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    expect(w.find('#bulkBar').exists()).toBe(true)
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    expect(store.tasks.selected.size).toBe(2)
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()
    expect(mockApi.tasks.run).toHaveBeenCalledTimes(2)
    expect(toast.success).toHaveBeenCalledWith('批量运行完成')
  })

  it('批量删除先确认', async () => {
    const { w } = setup([mk('a')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="delete"]').trigger('click')
    await flushPromises()
    expect(confirmMock).toHaveBeenCalled()
    expect(mockApi.tasks.remove).toHaveBeenCalledWith('a')
  })

  it('退出选择模式清空已选', async () => {
    const { store, w } = setup([mk('a')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    expect(store.tasks.selected.size).toBe(0)
    expect(w.find('#bulkBar').exists()).toBe(false)
  })

  it('每页 24 张卡，超出时出现分页', () => {
    const { w } = setup(Array.from({ length: 30 }, (_, i) => mk(`t${i}`)))
    expect(w.findAll('[data-test="task-card"]')).toHaveLength(24)
    expect(w.find('#tasksPager').exists()).toBe(true)
  })

  // 立即运行要等后端跑完；等不到结果时抓取仍在后台进行，提示里不能写「运行失败」
  it('运行请求超时时提示还在后台抓取，不报失败', async () => {
    mockApi.tasks.run.mockRejectedValue(new TimeoutError())
    mockApi.tasks.list.mockResolvedValue([mk('a')])
    const { w } = setup([mk('a')])
    await w.get('[data-act="run"]').trigger('click')
    await flushPromises()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith('「任务a」还在后台抓取，跑完后任务卡会自动更新')
  })

  // 每个运行请求要等后端跑完才返回（后端逐个跑），一次全发出去会占满浏览器对同一站点的 6 个连接：
  // 排不上的请求还没发出去就计时，超时后被当成「还在后台」其实根本没提交，页面上别的请求也跟着卡住。
  // 同时最多 2 个请求在路上，按勾选顺序逐个补上；所有勾选的任务卡立即显示「已提交，等待开始」
  it('批量运行同时最多 2 个请求在路上，按顺序补上，所有任务卡立即显示「已提交，等待开始」', async () => {
    const finish: Record<string, (v: unknown) => void> = {}
    mockApi.tasks.run.mockImplementation((id: string) => new Promise((resolve) => (finish[id] = resolve)))
    const { w } = setup([mk('a'), mk('b'), mk('c'), mk('d')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()

    const sent = () => mockApi.tasks.run.mock.calls.map((c) => c[0])
    expect(sent()).toEqual(['a', 'b'])
    expect(w.findAll('[data-test="task-result"]').map((r) => r.text())).toEqual(Array(4).fill('已提交，等待开始'))
    finish.a({ got: 1 })
    await flushPromises()
    expect(sent()).toEqual(['a', 'b', 'c'])
    finish.b({ got: 1 })
    await flushPromises()
    expect(sent()).toEqual(['a', 'b', 'c', 'd'])
    finish.c({ got: 1 })
    finish.d({ got: 1 })
    await flushPromises()
    expect(toast.success).toHaveBeenCalledWith('批量运行完成')
    expect(w.findAll('[data-test="task-result"]').map((r) => r.text())).not.toContain('已提交，等待开始')
  })

  // 已提交、还没拿到结果时再点一次运行，后端会再排一轮同样的抓取
  it('已提交还没结果的任务，运行按钮不可点，批量运行也不重复提交它', async () => {
    let finishA: (v: unknown) => void = () => {}
    mockApi.tasks.run.mockImplementationOnce(() => new Promise((resolve) => (finishA = resolve)))
    const { w } = setup([mk('a'), mk('b')])
    await w.get('[data-act="run"][data-id="a"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-act="run"][data-id="a"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-act="run"][data-id="b"]').attributes('disabled')).toBeUndefined()

    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()
    expect(mockApi.tasks.run.mock.calls.map((c) => c[0])).toEqual(['a', 'b'])
    expect(toast.info).toHaveBeenLastCalledWith('批量运行：1 个完成，1 个还在后台抓取')

    finishA({ got: 1 })
    await flushPromises()
    // 批量运行结束时已退出选择模式，卡片动作回来，a 的运行按钮恢复可点
    expect(w.find('#bulkBar').exists()).toBe(false)
    expect(w.get('[data-act="run"][data-id="a"]').attributes('disabled')).toBeUndefined()
  })

  // 「正在抓取」里的「再跑一次」等其它入口不经过任务卡的按钮，同样不能重复提交
  it('其它入口对已提交还没结果的任务再点运行，只提示，不再发请求', async () => {
    let finish: (v: unknown) => void = () => {}
    mockApi.tasks.run.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    useCrawlerStore()
    const { runTask } = useTaskActions()
    const first = runTask({ id: 'a', name: '任务a' })
    await runTask({ id: 'a', name: '任务a' })
    expect(mockApi.tasks.run).toHaveBeenCalledTimes(1)
    expect(toast.info).toHaveBeenLastCalledWith('「任务a」已提交，等待开始')
    finish({ got: 1 })
    await first
  })

  it('批量运行分开报告完成、失败和仍在后台的个数', async () => {
    mockApi.tasks.run
      .mockResolvedValueOnce({ got: 1 })
      .mockRejectedValueOnce(new TimeoutError())
      .mockRejectedValueOnce(new Error('boom'))
    mockApi.tasks.list.mockResolvedValue([mk('a'), mk('b'), mk('c')])
    const { w } = setup([mk('a'), mk('b'), mk('c')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()
    expect(mockApi.tasks.run).toHaveBeenCalledTimes(3)
    expect(toast.error).toHaveBeenCalledWith('批量运行：1 个完成，1 个失败，1 个还在后台抓取')
  })

  // 定时抓取还在进行时后端不重复起 run：提示原因，不报「运行失败」
  it('定时抓取还在进行时提示不会重复抓取，不报失败', async () => {
    mockApi.tasks.run.mockRejectedValue(new ApiError('该计划的定时抓取还在进行', 400, 'PLAN_RUN_BUSY'))
    const { w } = setup([mk('a')])
    await w.get('[data-act="run"]').trigger('click')
    await flushPromises()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith('「任务a」的定时抓取还在进行，这次不会重复抓，跑完后任务卡会自动更新')
  })

  // 定时抓取只在等重试：后端把重试提前了，提示说几个页面、多久后重试，而不是「还在进行」
  it.each([
    [{ retry_jobs: 3, expedited_jobs: 3, retry_in_s: 0 }, '「任务a」的定时抓取有 3 个页面抓失败在等重试，已改为马上重试，这次不会重复抓'],
    [{ retry_jobs: 2, expedited_jobs: 2, retry_in_s: 150 }, '「任务a」的定时抓取有 2 个页面抓失败在等重试，已提前到约 3 分钟后重试，这次不会重复抓'],
    [{ retry_jobs: 1, expedited_jobs: 0, retry_in_s: 30 }, '「任务a」的定时抓取有 1 个页面抓失败在等重试，约 30 秒后重试，这次不会重复抓'],
  ])('定时抓取在等重试时说清多久后重试 %#', async (retry, text) => {
    mockApi.tasks.run.mockRejectedValue(new ApiError('定时抓取在等重试', 200, 'PLAN_RUN_BUSY', { run_id: 'r1', trigger: 'cron', ...retry }))
    const { w } = setup([mk('a')])
    await w.get('[data-act="run"]').trigger('click')
    await flushPromises()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith(text)
  })

  // 挡住这次的是上一次立即运行（剩下的作业还在后台抓），不是定时抓取
  it.each([
    [{}, '「任务a」的上一轮立即运行还在后台抓取，这次不会重复抓，跑完后任务卡会自动更新'],
    [{ retry_jobs: 1, expedited_jobs: 1, retry_in_s: 0 }, '「任务a」的上一轮立即运行有 1 个页面抓失败在等重试，已改为马上重试，这次不会重复抓'],
  ])('上一轮立即运行还在后台时说清是哪一轮挡住了 %#', async (retry, text) => {
    mockApi.tasks.run.mockRejectedValue(new ApiError('上一轮立即运行还在后台抓取', 400, 'PLAN_RUN_BUSY', { run_id: 'r1', trigger: 'manual', ...retry }))
    const { w } = setup([mk('a')])
    await w.get('[data-act="run"]').trigger('click')
    await flushPromises()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith(text)
  })

  // 立即运行跑完自己那段就返回了，这一轮还没结束：不报「完成，抓到 N 条」
  it.each([
    [true, '「任务a」还在后台抓取，跑完后任务卡会自动更新'],
    [false, '「任务a」这一轮没跑完：剩下的任务要等采集服务运行时才会继续'],
  ])('这一轮没跑完时不报完成（后台 worker 在跑：%s）', async (workersActive, text) => {
    mockApi.tasks.run.mockResolvedValue({ got: 1, run_status: 'running', workers_active: workersActive })
    const { w } = setup([mk('a')])
    await w.get('[data-act="run"]').trigger('click')
    await flushPromises()
    expect(toast.success).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith(text)
  })

  it('批量运行把没人接着跑的一轮单独报出来', async () => {
    mockApi.tasks.run
      .mockResolvedValueOnce({ got: 1, run_status: 'success', workers_active: false })
      .mockResolvedValueOnce({ got: 1, run_status: 'running', workers_active: false })
    mockApi.tasks.list.mockResolvedValue([mk('a'), mk('b')])
    const { w } = setup([mk('a'), mk('b')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith('批量运行：1 个完成，1 个没跑完，剩下的要等采集服务运行')
  })

  it('批量运行里遇到定时抓取还在进行的任务，算作还在后台，不算失败', async () => {
    mockApi.tasks.run.mockResolvedValueOnce({ got: 1 }).mockRejectedValueOnce(new ApiError('该计划的定时抓取还在进行', 400, 'PLAN_RUN_BUSY'))
    mockApi.tasks.list.mockResolvedValue([mk('a'), mk('b')])
    const { w } = setup([mk('a'), mk('b')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.info).toHaveBeenLastCalledWith('批量运行：1 个完成，1 个还在后台抓取')
  })

  it('批量运行没有失败、但有的还在后台时不提示「完成」', async () => {
    mockApi.tasks.run.mockResolvedValueOnce({ got: 1 }).mockRejectedValueOnce(new TimeoutError())
    mockApi.tasks.list.mockResolvedValue([mk('a'), mk('b')])
    const { w } = setup([mk('a'), mk('b')])
    await w.get('[data-test="tasks-select-mode"]').trigger('click')
    await w.get('#bulkBar [data-bulk="all"]').trigger('click')
    await w.get('#bulkBar [data-bulk="run"]').trigger('click')
    await flushPromises()
    expect(toast.success).not.toHaveBeenCalledWith('批量运行完成')
    expect(toast.info).toHaveBeenLastCalledWith('批量运行：1 个完成，1 个还在后台抓取')
  })

  it('卡片的运行 / 启用开关走 store 动作并提示结果', async () => {
    const { w } = setup([mk('a')])
    await w.get('[data-act="run"]').trigger('click')
    await flushPromises()
    expect(mockApi.tasks.run).toHaveBeenCalledWith('a')
    expect(toast.success).toHaveBeenCalledWith('完成，抓到 2 条')
    await w.get('input[data-act="toggle"]').setValue(false)
    await flushPromises()
    expect(mockApi.tasks.toggle).toHaveBeenCalledWith('a', false)
  })
})
