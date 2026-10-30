// tests/unit/features/crawler/tasks-page.test.ts —— 任务页「控制中心」：便当格 + 任务卡片墙的接线
// 只 mock API 与副作用；store 用真实实现。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn().mockResolvedValue(true) }) }))
vi.mock('@/stores/app', () => ({ useAppStore: () => ({ markSynced: vi.fn(), onRefresh: vi.fn(() => vi.fn()) }) }))
const wsState = reactive({ connected: true, degraded: false })
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({ state: wsState, subscribe: vi.fn(() => vi.fn()), onDegradedChange: vi.fn(() => vi.fn()) }),
}))

const route = reactive<{ path: string; query: Record<string, string> }>({ path: '/admin/crawler/tasks', query: {} })
const router = { replace: vi.fn().mockResolvedValue(undefined) }
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => router }))

const mockApi = {
  tasks: { list: vi.fn(), upsert: vi.fn(), remove: vi.fn(), toggle: vi.fn(), run: vi.fn() },
  posters: { list: vi.fn(), refresh: vi.fn(), sections: vi.fn(), clearCache: vi.fn() },
  dash: { get: vi.fn() },
  stats: { sectionStock: vi.fn() },
  settings: { load: vi.fn(), save: vi.fn() },
  meta: vi.fn(),
  imports: { active: vi.fn() },
}
vi.mock('@/features/crawler/api', () => ({ useCrawlerApi: () => mockApi, IMPORT_TIMEOUT_MS: 1 }))

const { useCrawlerStore } = await import('@/features/crawler/store')
const TasksPage = (await import('@/features/crawler/TasksPage.vue')).default

const RouterLinkStub = defineComponent({
  props: { to: { type: [String, Object], required: true } },
  template: '<a :href="String(to)"><slot /></a>',
})
const TasksModalStub = defineComponent({
  props: { open: { type: Boolean, default: false } },
  template: '<div v-if="open" data-test="task-modal-open"></div>',
})

// 仪表盘在有正在抓取的任务时会起定时器，每个用例结束都卸载，避免定时器跨用例
const mounted: Array<ReturnType<typeof mount>> = []
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
})

function mountPage(errorHandler?: (err: unknown) => void) {
  const w = mount(TasksPage, {
    global: {
      stubs: { RouterLink: RouterLinkStub, Icon: true, TasksModal: TasksModalStub, CrawlerSettingsModal: true },
      config: errorHandler ? { errorHandler } : {},
    },
  })
  mounted.push(w)
  return w
}

const FAILED_TASK = {
  id: 'f1',
  name: 'FC2 精选',
  enabled: true,
  sources: ['sehuatang'],
  sections: ['FC2'],
  freq: 'daily',
  lastRun: Date.now() - 7_200_000,
  lastOk: false,
  lastCount: 0,
  healthStatus: 'failed',
  runStatus: 'failed',
  spark: [8, 7, 0],
}
const OK_TASK = { ...FAILED_TASK, id: 'o1', name: '每日有码新片', lastOk: true, healthStatus: 'success', runStatus: 'success' }

describe('TasksPage', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    route.query = {}
    mockApi.tasks.list.mockResolvedValue([FAILED_TASK, OK_TASK])
    mockApi.meta.mockResolvedValue({ sources: [{ id: 'sehuatang', label: 'SHT' }] })
    mockApi.stats.sectionStock.mockResolvedValue([{ name: '亚洲有码', value: 10 }])
    mockApi.dash.get.mockImplementation(async (range: string) => ({
      range,
      daily: [{ date: '2026-10-26', total: 12, by_source: { sht: 12 } }],
      rhythm: [],
      sections: [],
      live_run: { plan_id: 'o1', plan_name: '每日有码新片', progress_text: '1 / 2', progress_pct: 50 },
    }))
  })

  it('渲染 tab 区头、便当格与任务卡片墙；页面标题是视觉隐藏的 h1', async () => {
    const w = mountPage()
    await flushPromises()
    expect(w.get('h1').text()).toBe('抓取任务')
    expect(w.get('#btnGotoTasks').classes()).toContain('on')
    expect(w.find('[data-test="tasks-bento"]').exists()).toBe(true)
    expect(w.findAll('[data-test="task-card"]')).toHaveLength(2)
    expect(w.get('[data-test="tile-live"]').text()).toContain('每日有码新片')
  })

  it('挂载时加载任务、元数据、仪表盘（含 day 档）与库存', async () => {
    mountPage()
    await flushPromises()
    expect(mockApi.tasks.list).toHaveBeenCalled()
    expect(mockApi.meta).toHaveBeenCalled()
    expect(mockApi.dash.get).toHaveBeenCalledWith('month')
    expect(mockApi.dash.get).toHaveBeenCalledWith('day')
    expect(mockApi.stats.sectionStock).toHaveBeenCalledWith('sehuatang')
  })

  // 后端只在 run 开始 / 结束时推送；中间的作业进度要轮询才会动，跑完后要刷新一次任务卡
  it('有正在抓取的任务时每 5 秒刷新仪表盘，跑完后停止并刷新任务列表', async () => {
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.dash.get.mockClear()
      mockApi.tasks.list.mockClear()
      await vi.advanceTimersByTimeAsync(5_000)
      expect(mockApi.dash.get).toHaveBeenCalled()
      expect(mockApi.tasks.list).not.toHaveBeenCalled()

      mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], rhythm: [], sections: [], live_run: null }))
      await vi.advanceTimersByTimeAsync(5_000)
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      mockApi.dash.get.mockClear()
      await vi.advanceTimersByTimeAsync(15_000)
      expect(mockApi.dash.get).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('没有正在抓取的任务时不轮询仪表盘', async () => {
    mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], rhythm: [], sections: [], live_run: null }))
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.dash.get.mockClear()
      await vi.advanceTimersByTimeAsync(15_000)
      expect(mockApi.dash.get).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('离开任务页后停止轮询', async () => {
    vi.useFakeTimers()
    try {
      const w = mountPage()
      await vi.advanceTimersByTimeAsync(0)
      w.unmount()
      mounted.splice(mounted.indexOf(w), 1)
      mockApi.dash.get.mockClear()
      await vi.advanceTimersByTimeAsync(15_000)
      expect(mockApi.dash.get).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('「需要处理」一键只看失败任务', async () => {
    const w = mountPage()
    await flushPromises()
    await w.get('[data-test="attention-filter"]').trigger('click')
    expect(useCrawlerStore().tasks.filterStatus).toBe('failed')
    expect(w.findAll('[data-test="task-card"]')).toHaveLength(1)
  })

  it('「新建任务」（#btnNewTask）打开任务弹窗', async () => {
    const w = mountPage()
    await flushPromises()
    await w.get('#btnNewTask').trigger('click')
    expect(w.find('[data-test="task-modal-open"]').exists()).toBe(true)
  })

  it('带 ?new=1 进来时自动打开新建弹窗并清掉 query', async () => {
    route.query = { new: '1' }
    const w = mountPage()
    await flushPromises()
    expect(w.find('[data-test="task-modal-open"]').exists()).toBe(true)
    expect(router.replace).toHaveBeenCalled()
  })

  it('meta 缺 sources（空对象）时便当格重渲染不报错，库存来源回退到已知来源', async () => {
    mockApi.meta.mockResolvedValue({})
    const errorHandler = vi.fn()
    const w = mountPage(errorHandler)
    await flushPromises()
    expect(errorHandler).not.toHaveBeenCalled()
    const lib = w.find('[data-test="tile-library"]')
    expect(lib.exists()).toBe(true)
    expect(lib.findAll('[data-test="db-source-switch"] button').map((b) => b.attributes('data-value'))).toContain('sehuatang')
  })

  it('卡片点编辑打开弹窗', async () => {
    const w = mountPage()
    await flushPromises()
    await w.findAll('[data-act="edit"]')[0].trigger('click')
    expect(w.find('[data-test="task-modal-open"]').exists()).toBe(true)
  })
})
