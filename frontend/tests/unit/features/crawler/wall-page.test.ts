// tests/unit/features/crawler/wall-page.test.ts — 海报墙页面与详情弹层事件接线

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const toast = {
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
}

vi.mock('@/composables/useToast', () => ({
  useToast: () => toast,
}))

vi.mock('@/composables/useDebouncedSync', () => ({
  useDebouncedSync: (read: () => string, write: (value: string) => void) => ({
    model: read(),
    flush: () => write(read()),
  }),
}))

const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn(() => vi.fn())

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

const wsState = reactive({ connected: true, degraded: false })
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: wsState,
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

const mockApi = {
  meta: vi.fn(),
  posters: {
    list: vi.fn(),
    refresh: vi.fn(),
    sections: vi.fn(),
    detail: vi.fn(),
    deliver: vi.fn(),
    refreshExternalMeta: vi.fn(),
    clearCache: vi.fn(),
  },
  tasks: {
    list: vi.fn(),
    upsert: vi.fn(),
    remove: vi.fn(),
    toggle: vi.fn(),
    run: vi.fn(),
  },
  imports: {
    preview: vi.fn(),
    apply: vi.fn(),
    jobStatus: vi.fn(),
  },
  dash: { get: vi.fn() },
  stats: { sectionStock: vi.fn() },
  settings: { load: vi.fn(), save: vi.fn() },
}

vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => mockApi,
  IMPORT_TIMEOUT_MS: 15 * 60 * 1000,
}))

// 捕获 onBeforeRouteLeave 注册的 guard，供活跃导入导航保护测试直接调用。
let capturedRouteGuard: ((to: unknown, from: unknown) => unknown) | null = null
const routeState = reactive<{ query: Record<string, string> }>({ query: {} })
const routerReplace = vi.fn(async (to: { query: Record<string, string> }) => {
  routeState.query = to.query
})
vi.mock('vue-router', () => ({
  useRoute: () => routeState,
  useRouter: () => ({ replace: routerReplace }),
  onBeforeRouteLeave: (guard: (to: unknown, from: unknown) => unknown) => {
    capturedRouteGuard = guard
  },
  RouterLink: {
    props: { to: { type: [String, Object], required: true } },
    template: '<a><slot /></a>',
  },
}))

const RouterLinkStub = defineComponent({
  props: { to: { type: [String, Object], required: true } },
  template: '<a><slot /></a>',
})

const PosterDetailModalStub = defineComponent({
  emits: ['refresh', 'close', 'deliver'],
  template: `<button type="button" data-test="emit-external-refresh" @click="$emit('refresh', '1')">补全</button>`,
})

// 每个用例挂的海报墙都在监听同一个 route.query，不卸载会串到后面的用例里
enableAutoUnmount(afterEach)

const WallPage = (await import('@/features/crawler/WallPage.vue')).default

describe('WallPage poster detail integration', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.refresh.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.sections.mockResolvedValue([])
    mockApi.posters.refreshExternalMeta.mockResolvedValue({
      externalMeta: { status: 'fresh', provider: 'javdb' },
    })
  })

  it('forwards PosterDetailModal refresh events to the external metadata refresh action', async () => {
    const wrapper = mount(WallPage, {
      global: {
        plugins: [createPinia()],
        stubs: {
          RouterLink: RouterLinkStub,
          Icon: true,
          CrawlerSettingsModal: true,
          PosterGrid: true,
          PosterDetailModal: PosterDetailModalStub,
        },
      },
    })
    await flushPromises()

    await wrapper.get('[data-test="emit-external-refresh"]').trigger('click')

    expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1', { force: true })
  })

  it('loads settings on mount without waiting for the settings modal to open', async () => {
    mockApi.settings.load.mockResolvedValue({
      searchProviders: [{ name: 'Only', url: 'https://only.test/%s' }],
    })
    mount(WallPage, {
      global: {
        plugins: [createPinia()],
        stubs: {
          RouterLink: RouterLinkStub,
          Icon: true,
          CrawlerSettingsModal: true,
          PosterGrid: true,
          PosterDetailModal: PosterDetailModalStub,
        },
      },
    })
    await flushPromises()

    expect(mockApi.settings.load).toHaveBeenCalled()
  })

  it('passes the store searchProviders down to PosterDetailModal', async () => {
    mockApi.settings.load.mockResolvedValue({
      searchProviders: [{ name: 'Only', url: 'https://only.test/%s' }],
    })
    let captured: unknown = 'unset'
    const CaptureModal = defineComponent({
      props: { searchProviders: { type: Array, default: undefined } },
      setup(props) {
        // 在 render 中捕获，反映 settings 异步加载后的最新 prop 值。
        return () => {
          captured = props.searchProviders
          return null
        }
      },
    })
    mount(WallPage, {
      global: {
        plugins: [createPinia()],
        stubs: {
          RouterLink: RouterLinkStub,
          Icon: true,
          CrawlerSettingsModal: true,
          PosterGrid: true,
          PosterDetailModal: CaptureModal,
        },
      },
    })
    await flushPromises()

    expect(captured).toEqual([{ name: 'Only', url: 'https://only.test/%s' }])
  })

  it('不会把已成功的重复投递提示成失败', async () => {
    mockApi.posters.list.mockResolvedValue({
      items: [{ id: 1, title: 'Only', cover: '/cover.jpg', ts: Date.now(), status: 'new' }],
      total: 1,
      offset: 0,
      limit: 25,
    })
    mockApi.posters.deliver.mockResolvedValue({
      queued: false,
      already: true,
      status: 'success',
      provider: '115',
    })
    const PosterGridStub = defineComponent({
      emits: ['deliver'],
      template: '<button data-test="emit-deliver" @click="$emit(\'deliver\', 1)">投递</button>',
    })
    const wrapper = mountWall({ PosterGrid: PosterGridStub })
    await flushPromises()

    await wrapper.get('[data-test="emit-deliver"]').trigger('click')
    await flushPromises()

    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('已完成'))
  })

  it('不会把失败状态的成功 envelope 提示成已加入队列', async () => {
    mockApi.posters.list.mockResolvedValue({
      items: [{ id: 2, title: 'Failed', cover: '/cover.jpg', ts: Date.now(), status: 'new' }],
      total: 1,
      offset: 0,
      limit: 25,
    })
    mockApi.posters.deliver.mockResolvedValue({
      queued: false,
      already: false,
      status: 'failed',
      provider: '115',
    })
    const PosterGridStub = defineComponent({
      emits: ['deliver'],
      template: '<button data-test="emit-deliver" @click="$emit(\'deliver\', 2)">投递</button>',
    })
    const wrapper = mountWall({ PosterGrid: PosterGridStub })
    await flushPromises()

    await wrapper.get('[data-test="emit-deliver"]').trigger('click')
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('投递失败'))
    expect(toast.success).not.toHaveBeenCalledWith(expect.stringContaining('已加入'))
  })
})

// 导入向导入口 stub：可从测试触发 imported / busy-change 事件。
const ImportModalStub = defineComponent({
  props: { open: { type: Boolean, default: false } },
  emits: ['close', 'imported', 'busy-change'],
  template: `<div v-if="open" data-test="import-modal">
    <button data-test="emit-imported" @click="$emit('imported')">done</button>
    <button data-test="emit-busy-on" @click="$emit('busy-change', true)">busy-on</button>
    <button data-test="emit-busy-off" @click="$emit('busy-change', false)">busy-off</button>
  </div>`,
})

function mountWall(extraStubs: Record<string, unknown> = {}, attachTo?: HTMLElement) {
  return mount(WallPage, {
    attachTo,
    global: {
      plugins: [createPinia()],
      stubs: {
        RouterLink: RouterLinkStub,
        Icon: true,
        CrawlerSettingsModal: true,
        PosterGrid: true,
        PosterDetailModal: PosterDetailModalStub,
        CrawlerImportModal: ImportModalStub,
        ...extraStubs,
      },
    },
  })
}

describe('WallPage 导入数据入口', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    capturedRouteGuard = null
    mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.refresh.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.settings.load.mockResolvedValue({})
  })

  // store 常驻：离开海报墙 dispose 会注销顶栏「刷新」，回来时要重新接上
  it('离开再回到海报墙后，顶栏「刷新」仍然重新加载', async () => {
    const listeners = new Set<() => void>()
    mockOnRefresh.mockImplementation(((fn: () => void) => {
      listeners.add(fn)
      return () => listeners.delete(fn)
    }) as never)
    const pinia = createPinia()
    setActivePinia(pinia)
    const opts = { global: { plugins: [pinia], stubs: { RouterLink: RouterLinkStub, Icon: true, CrawlerSettingsModal: true, PosterGrid: true, PosterDetailModal: PosterDetailModalStub, CrawlerImportModal: ImportModalStub } } }
    mount(WallPage, opts).unmount()
    await flushPromises()
    const again = mount(WallPage, opts)
    await flushPromises()
    mockApi.posters.list.mockClear()

    for (const fn of [...listeners]) fn()
    await flushPromises()

    expect(listeners.size).toBe(1)
    expect(mockApi.posters.list).toHaveBeenCalled()
    again.unmount()
    mockOnRefresh.mockImplementation((() => vi.fn()) as never)
  })

  it('渲染「导入数据」按钮', async () => {
    const wrapper = mountWall()
    await flushPromises()
    expect(wrapper.get('[data-test="crawler-import-open"]')).toBeTruthy()
  })

  it('点击按钮打开导入 modal', async () => {
    const wrapper = mountWall()
    await flushPromises()
    expect(wrapper.find('[data-test="import-modal"]').exists()).toBe(false)
    await wrapper.get('[data-test="crawler-import-open"]').trigger('click')
    expect(wrapper.get('[data-test="import-modal"]')).toBeTruthy()
  })

  it('imported 事件清 poster 缓存并强制刷新', async () => {
    const wrapper = mountWall()
    await flushPromises()
    await wrapper.get('[data-test="crawler-import-open"]').trigger('click')

    mockApi.posters.refresh.mockClear()
    await wrapper.get('[data-test="emit-imported"]').trigger('click')
    await flushPromises()

    expect(mockApi.posters.clearCache).toHaveBeenCalledTimes(1)
    expect(mockApi.posters.refresh).toHaveBeenCalledTimes(1)
  })

  it('busy 期间 route leave guard 阻止普通离开', async () => {
    const wrapper = mountWall()
    await flushPromises()
    await wrapper.get('[data-test="crawler-import-open"]').trigger('click')
    await wrapper.get('[data-test="emit-busy-on"]').trigger('click')

    expect(capturedRouteGuard).toBeTruthy()
    const result = capturedRouteGuard!({ path: '/admin/crawler/tasks' }, { path: '/admin/crawler' })
    expect(result).toBe(false)
  })

  it('busy 期间放行登录跳转 /login', async () => {
    const wrapper = mountWall()
    await flushPromises()
    await wrapper.get('[data-test="crawler-import-open"]').trigger('click')
    await wrapper.get('[data-test="emit-busy-on"]').trigger('click')

    const result = capturedRouteGuard!({ path: '/login' }, { path: '/admin/crawler' })
    expect(result).not.toBe(false)
  })

  it('busy 期间放行 public meta 路由，避免认证跳转被拦截', async () => {
    const wrapper = mountWall()
    await flushPromises()
    await wrapper.get('[data-test="crawler-import-open"]').trigger('click')
    await wrapper.get('[data-test="emit-busy-on"]').trigger('click')

    const result = capturedRouteGuard!(
      { path: '/public-auth', meta: { public: true } },
      { path: '/admin/crawler' },
    )
    expect(result).not.toBe(false)
  })

  it('非 busy 时 route leave guard 放行普通离开', async () => {
    const wrapper = mountWall()
    await flushPromises()
    await wrapper.get('[data-test="crawler-import-open"]').trigger('click')
    await wrapper.get('[data-test="emit-busy-on"]').trigger('click')
    await wrapper.get('[data-test="emit-busy-off"]').trigger('click')

    const result = capturedRouteGuard!({ path: '/admin/crawler/tasks' }, { path: '/admin/crawler' })
    expect(result).not.toBe(false)
  })

  it('板块筛选项来自全库端点（非仅当前页派生）', async () => {
    // 端点返回全库板块，即使当前页海报里没有这些板块也应完整列出。
    mockApi.posters.list.mockResolvedValue({
      items: [{ id: 1, title: 'A', cover: '', source: 'sehuatang', section: '亚洲', ts: Date.now() }],
      total: 1,
      offset: 0,
      limit: 28,
    })
    mockApi.posters.sections.mockResolvedValue(['亚洲', '欧美', '动漫原创'])
    mockApi.stats.sectionStock.mockResolvedValue([])
    const wrapper = mountWall()
    await flushPromises()

    // 板块 rail 包含「全部」+ 端点返回的全部板块（库存未知时中文排序）
    const values = wrapper
      .findAll('[data-test="section-rail"] button')
      .map((b) => b.attributes('data-value'))
    expect(values).toEqual(['', '动漫原创', '欧美', '亚洲'])
  })
})

// 网格探针：暴露 skeleton prop，断言首屏骨架 / 刷新不闪骨架。
const PosterGridProbe = defineComponent({
  props: { skeleton: { type: Boolean, default: false } },
  template: '<div data-test="grid" :data-skeleton="String(skeleton)"></div>',
})

describe('WallPage 重设计：筛选与状态', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 28 })
    mockApi.posters.refresh.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 28 })
    mockApi.posters.sections.mockResolvedValue([])
    mockApi.stats.sectionStock.mockResolvedValue([])
    mockApi.settings.load.mockResolvedValue({})
  })

  it('板块 rail 按全库库存量排序（取 source=all 的库存）', async () => {
    mockApi.posters.sections.mockResolvedValue(['亚洲', '欧美', '动漫原创'])
    mockApi.stats.sectionStock.mockResolvedValue([
      { name: '欧美', value: 10 },
      { name: '亚洲', value: 500 },
    ])
    const wrapper = mountWall()
    await flushPromises()
    expect(mockApi.stats.sectionStock).toHaveBeenCalledWith('all')
    const values = wrapper
      .findAll('[data-test="section-rail"] button')
      .map((b) => b.attributes('data-value'))
    expect(values).toEqual(['', '亚洲', '欧美', '动漫原创'])
  })

  it('点板块 chip 直接按板块走服务端筛选，选中态随之切换', async () => {
    mockApi.posters.sections.mockResolvedValue(['亚洲有码'])
    const wrapper = mountWall()
    await flushPromises()
    mockApi.posters.list.mockClear()
    const chip = wrapper.get('[data-test="section-rail"] button[data-value="亚洲有码"]')
    await chip.trigger('click')
    await flushPromises()
    expect(mockApi.posters.list).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: '亚洲有码', offset: 0 }),
      { signal: expect.any(AbortSignal) },
    )
    expect(chip.attributes('aria-pressed')).toBe('true')
    expect(
      wrapper.get('[data-test="section-rail"] button[data-value=""]').attributes('aria-pressed'),
    ).toBe('false')
  })

  it('时间 / Emby 分段控件一击切换筛选', async () => {
    const wrapper = mountWall()
    await flushPromises()
    mockApi.posters.list.mockClear()
    await wrapper.get('[data-test="wall-time"] button[data-value="7d"]').trigger('click')
    await flushPromises()
    expect(mockApi.posters.list).toHaveBeenLastCalledWith(
      expect.objectContaining({ range: '7d' }),
      { signal: expect.any(AbortSignal) },
    )
    await wrapper.get('[data-test="wall-emby"] button[data-value="out"]').trigger('click')
    await flushPromises()
    expect(mockApi.posters.list).toHaveBeenLastCalledWith(
      expect.objectContaining({ emby: 'out', range: '7d' }),
      { signal: expect.any(AbortSignal) },
    )
  })

  it('区头只显示当前筛选的全库命中数，不再展示只统计当前页的 KPI', async () => {
    mockApi.posters.list.mockResolvedValue({ items: [], total: 4321, offset: 0, limit: 28 })
    const wrapper = mountWall()
    await flushPromises()
    expect(wrapper.get('#wallCount').text()).toBe('4,321')
    expect(wrapper.text()).not.toContain('24h 新增')
    expect(wrapper.find('.meta-chip').exists()).toBe(false)
  })

  it('首屏加载中显示骨架；刷新时保留现有海报，不闪骨架', async () => {
    let resolveList: (v: unknown) => void = () => {}
    mockApi.posters.list.mockReturnValue(new Promise((r) => (resolveList = r)))
    const wrapper = mountWall({ PosterGrid: PosterGridProbe })
    await flushPromises()
    expect(wrapper.get('[data-test="grid"]').attributes('data-skeleton')).toBe('true')

    resolveList({
      items: [{ id: 1, title: 'A', cover: '', source: 'sht', ts: Date.now(), status: 'new' }],
      total: 1,
      offset: 0,
      limit: 28,
    })
    await flushPromises()
    expect(wrapper.get('[data-test="grid"]').attributes('data-skeleton')).toBe('false')

    let resolveRefresh: (v: unknown) => void = () => {}
    mockApi.posters.refresh.mockReturnValue(new Promise((r) => (resolveRefresh = r)))
    await wrapper.get('#btnRefresh').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-test="grid"]').attributes('data-skeleton')).toBe('false')
    resolveRefresh({ items: [], total: 0, offset: 0, limit: 28 })
    await flushPromises()
  })

  it('把默认投递目标与保存位置传给详情弹层（主按钮写明投到哪）', async () => {
    mockApi.settings.load.mockResolvedValue({
      defaults: { target: '115', directory_cid_115: 101, directory_label_115: '/云下载/NSFW' },
    })
    const captured: Record<string, unknown> = {}
    const CaptureModal = defineComponent({
      props: { deliverTarget: { type: String, default: '' }, deliverNote: { type: String, default: '' } },
      setup(props) {
        return () => {
          captured.target = props.deliverTarget
          captured.note = props.deliverNote
          return null
        }
      },
    })
    mountWall({ PosterDetailModal: CaptureModal })
    await flushPromises()
    expect(captured).toEqual({ target: '115', note: '保存至 115 · /云下载/NSFW' })
  })

  it('CloudDrive2 目标的保存位置指向配置页；未选 115 目录时写默认离线目录', async () => {
    const captured: Record<string, unknown> = {}
    const CaptureModal = defineComponent({
      props: { deliverTarget: { type: String, default: '' }, deliverNote: { type: String, default: '' } },
      setup(props) {
        return () => {
          captured.target = props.deliverTarget
          captured.note = props.deliverNote
          return null
        }
      },
    })
    mockApi.settings.load.mockResolvedValue({ defaults: { target: 'cd2' } })
    const first = mountWall({ PosterDetailModal: CaptureModal })
    await flushPromises()
    expect(captured).toEqual({ target: 'CloudDrive2', note: '保存位置在「配置 → CloudDrive2」中管理' })
    first.unmount()

    setActivePinia(createPinia())
    mockApi.settings.load.mockResolvedValue({ defaults: { target: '115', directory_label_115: '' } })
    mountWall({ PosterDetailModal: CaptureModal })
    await flushPromises()
    expect(captured).toEqual({ target: '115', note: '保存至 115 默认离线目录' })
  })

  it('空结果显示空态与「新建抓取任务」入口', async () => {
    const wrapper = mountWall()
    await flushPromises()
    expect(wrapper.find('#wallEmpty').exists()).toBe(true)
    expect(wrapper.find('#btnEmptyNewTask').exists()).toBe(true)
  })

  it('板块 rail 支持鼠标滚轮横向滚动', async () => {
    mockApi.posters.sections.mockResolvedValue(['A', 'B', 'C'])
    const wrapper = mountWall()
    await flushPromises()
    const rail = wrapper.get('[data-test="section-rail"]')
    const el = rail.element as HTMLElement
    let left = 0
    Object.defineProperty(el, 'scrollWidth', { configurable: true, value: 1000 })
    Object.defineProperty(el, 'clientWidth', { configurable: true, value: 300 })
    Object.defineProperty(el, 'scrollLeft', {
      configurable: true,
      get: () => left,
      set: (v: number) => {
        left = v
      },
    })
    await rail.trigger('wheel', { deltaY: 120, deltaX: 0 })
    expect(left).toBe(120)
  })
})

describe('WallPage 筛选和页码同步到 URL', () => {
  const stubs = {
    RouterLink: RouterLinkStub,
    Icon: true,
    CrawlerSettingsModal: true,
    PosterGrid: true,
    PosterDetailModal: true,
    CrawlerImportModal: true,
  }

  beforeEach(() => {
    routeState.query = {}
    routerReplace.mockClear()
    vi.clearAllMocks()
    mockApi.posters.list.mockResolvedValue({ items: [], total: 100, offset: 0, limit: 28 })
    mockApi.posters.sections.mockResolvedValue([])
    mockApi.stats.sectionStock.mockResolvedValue([])
    mockApi.settings.load.mockResolvedValue({})
  })

  function mountWall() {
    const pinia = createPinia()
    setActivePinia(pinia)
    return mount(WallPage, { global: { plugins: [pinia], stubs } })
  }

  it('带筛选打开：第一次请求就用 URL 里的条件', async () => {
    routeState.query = { q: 'abc', section: 'S', time: '7d', emby: 'in', page: '2' }
    mountWall()
    await flushPromises()
    expect(mockApi.posters.list).toHaveBeenCalledTimes(1)
    expect(mockApi.posters.list.mock.calls[0][0]).toMatchObject({
      q: 'abc',
      section: 'S',
      range: '7d',
      emby: 'in',
      offset: 28,
    })
  })

  it('改筛选后 URL 跟着变，用 replace 不堆历史', async () => {
    const wrapper = mountWall()
    await flushPromises()
    await wrapper.get('[data-test="wall-emby"] button[data-value="in"]').trigger('click')
    await flushPromises()
    expect(routerReplace).toHaveBeenLastCalledWith({ query: { emby: 'in' } })
    expect(routeState.query).toEqual({ emby: 'in' })
  })

  it('URL 被外部改了（站内链接）就按 URL 重新取', async () => {
    mountWall()
    await flushPromises()
    mockApi.posters.list.mockClear()
    routeState.query = { section: 'X' }
    await flushPromises()
    expect(mockApi.posters.list).toHaveBeenCalledTimes(1)
    expect(mockApi.posters.list.mock.calls[0][0]).toMatchObject({ section: 'X', offset: 0 })
  })

  it('没带筛选回到海报墙时保留当前筛选，并写回 URL', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const { useCrawlerStore } = await import('@/features/crawler/store')
    useCrawlerStore().wall.filters.section = 'Kept'
    mount(WallPage, { global: { plugins: [pinia], stubs } })
    await flushPromises()
    expect(mockApi.posters.list.mock.calls[0][0]).toMatchObject({ section: 'Kept' })
    expect(routerReplace).toHaveBeenLastCalledWith({ query: { section: 'Kept' } })
  })
})

describe('WallPage 头部摘要 / 清除筛选 / 快捷键 / 疏密', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    routeState.query = {}
    localStorage.clear()
    mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.sections.mockResolvedValue([])
    mockApi.settings.load.mockResolvedValue({})
  })

  it('摘要只列生效的筛选；没筛选时不显示「清除筛选」', async () => {
    const wrapper = mountWall()
    await flushPromises()
    expect(wrapper.get('[data-test="wall-summary"]').text()).toBe('全部板块')
    expect(wrapper.find('[data-test="wall-clear"]').exists()).toBe(false)
  })

  it('有筛选时摘要列出各项，「清除筛选」一次回到默认并重新加载', async () => {
    routeState.query = { section: '板块 A', emby: 'in', q: 'ABC' }
    const wrapper = mountWall()
    await flushPromises()
    expect(wrapper.get('[data-test="wall-summary"]').text()).toBe('板块 A · 已入库 · 搜索「ABC」')
    mockApi.posters.list.mockClear()

    await wrapper.get('[data-test="wall-clear"]').trigger('click')
    await flushPromises()

    const { useCrawlerStore } = await import('@/features/crawler/store')
    const f = useCrawlerStore().wall.filters
    expect([f.section, f.query, f.time, f.emby]).toEqual(['', '', 'all', 'all'])
    expect(mockApi.posters.list).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-test="wall-clear"]').exists()).toBe(false)
  })

  it('按 / 聚焦搜索框；正在输入或带修饰键时不抢', async () => {
    const wrapper = mountWall({}, document.body)
    await flushPromises()
    const search = wrapper.get('#searchInput').element as HTMLInputElement

    window.dispatchEvent(new KeyboardEvent('keydown', { key: '/', metaKey: true, cancelable: true }))
    expect(document.activeElement).not.toBe(search)

    const ev = new KeyboardEvent('keydown', { key: '/', cancelable: true })
    window.dispatchEvent(ev)
    expect(document.activeElement).toBe(search)
    expect(ev.defaultPrevented).toBe(true)

    // 已经在输入框里打字时，/ 要能正常输入
    const inSearch = new KeyboardEvent('keydown', { key: '/', bubbles: true, cancelable: true })
    search.dispatchEvent(inSearch)
    expect(inSearch.defaultPrevented).toBe(false)
  })

  it('疏密切换传给网格并记住', async () => {
    mockApi.posters.list.mockResolvedValue({ items: [{ id: '1', title: 't', cover: '', source: 's', ts: 1 }], total: 1, offset: 0, limit: 25 })
    const wrapper = mountWall({ PosterGrid: defineComponent({ props: ['density'], template: '<div data-test="grid" :data-density="density" />' }) })
    await flushPromises()
    expect(wrapper.get('[data-test="grid"]').attributes('data-density')).toBe('comfy')
    await wrapper.get('[data-test="density-compact"]').trigger('click')
    expect(wrapper.get('[data-test="grid"]').attributes('data-density')).toBe('compact')
    expect(wrapper.get('[data-test="density-compact"]').attributes('aria-pressed')).toBe('true')
    expect(localStorage.getItem('snh_crawler_wall_density')).toBe('compact')
  })
})

describe('WallPage 工具区吸顶', () => {
  let fire: ((entries: Array<Partial<IntersectionObserverEntry>>) => void) | null = null
  let dockPosition = 'sticky'
  const realGetComputedStyle = window.getComputedStyle

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    routeState.query = {}
    mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.sections.mockResolvedValue([])
    mockApi.settings.load.mockResolvedValue({})
    fire = null
    dockPosition = 'sticky'
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        constructor(cb: (entries: Array<Partial<IntersectionObserverEntry>>) => void) {
          fire = cb
        }
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
    vi.spyOn(window, 'getComputedStyle').mockImplementation((el: Element, pseudo?: string | null) =>
      el.matches('[data-test="wall-dock"]') ? ({ position: dockPosition } as CSSStyleDeclaration) : realGetComputedStyle(el, pseudo),
    )
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
      return this.matches('[data-test="wall-dock"]') ? 92 : 0
    })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('哨兵滚出顶栏后收成一行，外层用 min-height 撑住原高度；滚回来时撤掉', async () => {
    const wrapper = mountWall()
    await flushPromises()
    const dock = () => wrapper.get('[data-test="wall-dock"]')
    expect(dock().classes()).not.toContain('is-stuck')

    fire?.([{ isIntersecting: false }])
    await flushPromises()
    expect(dock().classes()).toContain('is-stuck')
    expect((dock().element as HTMLElement).style.minHeight).toBe('92px')

    fire?.([{ isIntersecting: true }])
    await flushPromises()
    expect(dock().classes()).not.toContain('is-stuck')
    expect((dock().element as HTMLElement).style.minHeight).toBe('')
  })

  it('手机上工具区不是 sticky，哨兵滚出去也不进入吸顶态', async () => {
    dockPosition = 'static'
    const wrapper = mountWall()
    await flushPromises()
    fire?.([{ isIntersecting: false }])
    await flushPromises()
    expect(wrapper.get('[data-test="wall-dock"]').classes()).not.toContain('is-stuck')
  })
})
