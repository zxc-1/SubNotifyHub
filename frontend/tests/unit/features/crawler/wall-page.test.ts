// tests/unit/features/crawler/wall-page.test.ts — 海报墙页面与详情弹层事件接线

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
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
vi.mock('vue-router', () => ({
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

function mountWall(extraStubs: Record<string, unknown> = {}) {
  return mount(WallPage, {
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
      limit: 25,
    })
    mockApi.posters.sections.mockResolvedValue(['亚洲', '欧美', '动漫原创'])
    const wrapper = mountWall()
    await flushPromises()

    // 板块 chip 的 popover 应包含「全部」+ 端点返回的全部板块（中文排序）
    const sectionChip = wrapper.find('[data-filter="section"]')
    expect(sectionChip.exists()).toBe(true)
    const values = sectionChip
      .findAll('[data-popover] .popover-item')
      .map((b) => b.attributes('data-value'))
    expect(values).toEqual(['', '动漫原创', '欧美', '亚洲'])
  })
})
