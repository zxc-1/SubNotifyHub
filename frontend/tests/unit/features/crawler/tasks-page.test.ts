// tests/unit/features/crawler/tasks-page.test.ts —— 任务页「控制中心」：便当格 + 任务卡片墙的接线
// 只 mock API 与副作用；store 用真实实现。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn().mockResolvedValue(true) }) }))
// 顶栏「刷新」的监听表：真实的注册 / 注销语义，用来测离开再回来后刷新还管不管用
const refreshListeners = vi.hoisted(() => new Set<() => void>())
vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: vi.fn(),
    onRefresh: (fn: () => void) => {
      refreshListeners.add(fn)
      return () => refreshListeners.delete(fn)
    },
  }),
}))
const wsState = reactive({ connected: true, degraded: false })
// 记下各频道的推送回调，用来模拟后端推 run 状态
type WsHandler = (evt: { channel: string; type: string; data: Record<string, unknown>; ts: number }) => void
const wsHandlers = new Map<string, WsHandler>()
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: wsState,
    subscribe: (channel: string, handler: WsHandler) => {
      wsHandlers.set(channel, handler)
      return () => wsHandlers.delete(channel)
    },
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

const route = reactive<{ path: string; query: Record<string, string> }>({ path: '/admin/crawler/tasks', query: {} })
const router = { replace: vi.fn().mockResolvedValue(undefined) }
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => router }))

const mockApi = {
  tasks: { list: vi.fn(), upsert: vi.fn(), remove: vi.fn(), toggle: vi.fn(), run: vi.fn() },
  posters: { list: vi.fn(), refresh: vi.fn(), sections: vi.fn(), clearCache: vi.fn() },
  dash: { get: vi.fn(), live: vi.fn() },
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
    refreshListeners.clear()
    wsHandlers.clear()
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
    let step = 1
    mockApi.dash.live.mockImplementation(async () => ({
      live_run: { plan_id: 'o1', plan_name: '每日有码新片', progress_text: `${Math.min(step++, 2)} / 3`, progress_pct: 50 },
      queued: 0,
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

  // 后端只在 run 开始 / 结束时推送；中间的作业进度要轮询才会动。轮询走只查正在跑的 run 的
  // /task-dash/live，不再每 5 秒重算 41 万行的整份仪表盘；跑完后刷新一次任务卡和仪表盘。
  it('有正在抓取的任务时每 5 秒轮询轻量端点，不拉整份仪表盘；跑完后停止并各刷新一次', async () => {
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.dash.get.mockClear()
      mockApi.tasks.list.mockClear()
      await vi.advanceTimersByTimeAsync(5_000)
      expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
      expect(mockApi.dash.get).not.toHaveBeenCalled()
      expect(mockApi.tasks.list).not.toHaveBeenCalled()

      mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
      mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], rhythm: [], sections: [], live_run: null }))
      await vi.advanceTimersByTimeAsync(5_000)
      // 轮询发现跑完：补刷新等一个合并窗口（随后到的结束推送并进同一次）
      await vi.advanceTimersByTimeAsync(1_000)
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      expect(mockApi.dash.get).toHaveBeenCalledWith('month')
      mockApi.dash.live.mockClear()
      mockApi.dash.get.mockClear()
      await vi.advanceTimersByTimeAsync(60_000)
      expect(mockApi.dash.live).not.toHaveBeenCalled()
      expect(mockApi.dash.get).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  // 结束推送已经拉过整份仪表盘、看到跑完了：轮询随之停下，不再重复拉一遍任务和仪表盘
  it('结束推送拉回的仪表盘已显示跑完时，轮询停止后不重复刷新', async () => {
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
      mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], rhythm: [], sections: [], live_run: null }))
      mockApi.dash.get.mockClear()
      mockApi.dash.live.mockClear()
      mockApi.tasks.list.mockClear()

      wsHandlers.get('crawler.tasks')!({
        channel: 'crawler.tasks',
        type: 'task.updated',
        ts: Date.now() / 1000,
        data: { task: { id: 'run-1', plan_id: 'o1', status: 'success', summary: {} } },
      })
      await vi.advanceTimersByTimeAsync(2_000)
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      expect(mockApi.dash.live).not.toHaveBeenCalled()

      await vi.advanceTimersByTimeAsync(60_000)
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      expect(mockApi.dash.live).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  // run 卡住（进度一直不动）时退避到 30 秒一次，不再无限地每 5 秒查一次；进度一动就回到 5 秒
  it('进度不动时轮询退避到 30 秒一次，进度变化后回到 5 秒', async () => {
    mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 'o1', progress_text: '1 / 3' }, queued: 0 })
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.dash.live.mockClear()
      await vi.advanceTimersByTimeAsync(120_000)
      // 5 → 10 → 20 → 30 → 30 → 30（累计 125 秒）；不退避的话是 24 次
      expect(mockApi.dash.live.mock.calls.length).toBeLessThanOrEqual(6)

      // 进度开始变：退避后的下一次轮询发现变化，之后回到每 5 秒一次
      let done = 1
      mockApi.dash.live.mockImplementation(async () => ({ live_run: { plan_id: 'o1', progress_text: `${++done} / 99` }, queued: 0 }))
      await vi.advanceTimersByTimeAsync(30_000)
      mockApi.dash.live.mockClear()
      await vi.advanceTimersByTimeAsync(5_000)
      expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('页面切到后台时暂停轮询，回到前台立即查一次再接着轮询', async () => {
    vi.useFakeTimers()
    let state: DocumentVisibilityState = 'visible'
    const spy = vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => state)
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      state = 'hidden'
      document.dispatchEvent(new Event('visibilitychange'))
      mockApi.dash.live.mockClear()
      await vi.advanceTimersByTimeAsync(60_000)
      expect(mockApi.dash.live).not.toHaveBeenCalled()

      state = 'visible'
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(0)
      expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
      await vi.advanceTimersByTimeAsync(5_000)
      expect(mockApi.dash.live).toHaveBeenCalledTimes(2)
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  // 点了运行、后端还没开始（排队或规划慢、WebSocket 不通）时也继续轮询，开始跑后「正在抓取」能自己出现
  it('点运行后还没开始跑也继续轮询，直到「正在抓取」出现', async () => {
    mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], rhythm: [], sections: [], live_run: null }))
    mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
    mockApi.tasks.run.mockReturnValue(new Promise(() => {}))
    vi.useFakeTimers()
    try {
      const w = mountPage()
      await vi.advanceTimersByTimeAsync(0)
      await w.get('[data-act="run"][data-id="o1"]').trigger('click')
      await vi.advanceTimersByTimeAsync(2_000)
      expect(w.get('[data-test="tile-live"]').text()).not.toContain('正在抓取每日有码新片')
      mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 'o1', plan_name: '每日有码新片', progress_text: '0 / 2' }, queued: 0 })
      await vi.advanceTimersByTimeAsync(10_000)
      expect(w.get('[data-test="live-name"]').text()).toBe('每日有码新片')
    } finally {
      vi.useRealTimers()
    }
  })

  it('排队的下一个任务开始跑时刷新任务卡（上一个已跑完）', async () => {
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.tasks.list.mockClear()
      mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 'f1', plan_name: 'FC2 精选', progress_text: '0 / 1' }, queued: 0 })
      await vi.advanceTimersByTimeAsync(5_000)
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('「正在抓取」显示后面还有几个手动运行在排队', async () => {
    mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 'o1', plan_name: '每日有码新片', progress_text: '1 / 2' }, queued: 2 })
    vi.useFakeTimers()
    try {
      const w = mountPage()
      await vi.advanceTimersByTimeAsync(0)
      expect(w.find('[data-test="live-queued"]').exists()).toBe(false)
      await vi.advanceTimersByTimeAsync(5_000)
      expect(w.get('[data-test="live-queued"]').text()).toBe('后面还有 2 个排队')
    } finally {
      vi.useRealTimers()
    }
  })

  it('轮询请求还没回来时切到后台，回来后不再排下一次', async () => {
    vi.useFakeTimers()
    let state: DocumentVisibilityState = 'visible'
    const spy = vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => state)
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      let release: (v: unknown) => void = () => {}
      mockApi.dash.live.mockReturnValueOnce(new Promise((resolve) => (release = resolve)))
      await vi.advanceTimersByTimeAsync(5_000)
      state = 'hidden'
      document.dispatchEvent(new Event('visibilitychange'))
      release({ live_run: { plan_id: 'o1', progress_text: '2 / 3' }, queued: 0 })
      mockApi.dash.live.mockClear()
      await vi.advanceTimersByTimeAsync(60_000)
      expect(mockApi.dash.live).not.toHaveBeenCalled()
    } finally {
      spy.mockRestore()
      vi.useRealTimers()
    }
  })

  // store 是常驻的：原来「刷新」监听只在建 store 时注册一次，离开页面 dispose 时注销后再也不注册，
  // 回到任务页后点顶栏「刷新」没反应
  it('离开再回到任务页后，顶栏「刷新」仍然重新加载', async () => {
    const first = mountPage()
    await flushPromises()
    first.unmount()
    mounted.splice(mounted.indexOf(first), 1)
    mountPage()
    await flushPromises()
    mockApi.tasks.list.mockClear()

    for (const fn of [...refreshListeners]) fn()
    await flushPromises()

    expect(refreshListeners.size).toBe(1)
    expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
  })

  it('没有正在抓取的任务时不轮询', async () => {
    mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], rhythm: [], sections: [], live_run: null }))
    vi.useFakeTimers()
    try {
      mountPage()
      await vi.advanceTimersByTimeAsync(0)
      mockApi.dash.get.mockClear()
      await vi.advanceTimersByTimeAsync(15_000)
      expect(mockApi.dash.get).not.toHaveBeenCalled()
      expect(mockApi.dash.live).not.toHaveBeenCalled()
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
      mockApi.dash.live.mockClear()
      await vi.advanceTimersByTimeAsync(15_000)
      expect(mockApi.dash.get).not.toHaveBeenCalled()
      expect(mockApi.dash.live).not.toHaveBeenCalled()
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
