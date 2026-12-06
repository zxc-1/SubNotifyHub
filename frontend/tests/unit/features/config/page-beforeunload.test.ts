import { mount } from '@vue/test-utils'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, reactive, ref } from 'vue'

const isDirty = ref(false)
const dirtyCount = ref(0)
const confirmMock = vi.fn()
const chooseMock = vi.fn()

const mockStore = {
  activeService: ref('emby'),
  loading: ref(false),
  error: ref(null),
  ready: ref(true),
  services: ref({
    emby: { status: 'idle' },
    tmdb: { status: 'idle' },
    webhook: { status: 'idle' },
    notifier: { status: 'idle' },
    telegram: { status: 'idle' },
    cloud115: { status: 'idle' },
    rapid: { status: 'idle' },
    cd2: { status: 'idle' },
    forward: { status: 'idle' },
    hdhive: { status: 'idle' },
  }),
  dirtyCount,
  isDirty,
  saving: ref(false),
  lastSavedAt: ref(Date.now()),
  unreadableSecrets: ref([]),
  loadConfig: vi.fn(),
  refreshDeadletterPending: vi.fn(),
  probeAll: vi.fn(),
  saveConfig: vi.fn(),
  discard: vi.fn(),
  dispose: vi.fn(),
  setActiveService: vi.fn(),
  api: {
    migration: {
      export: vi.fn(),
      import: vi.fn(),
    },
  },
}

vi.mock('@/features/config/store', () => ({
  useConfigStore: () => mockStore,
}))

// 别的页面用 /admin/config?service=<id> 直达某个服务面板（秒传页的齿轮、失败卡片的「去配置」）
const route = reactive({ path: '/admin/config', query: {} as Record<string, string> })

vi.mock('pinia', async (importOriginal) => {
  const actual = await importOriginal<typeof import('pinia')>()
  return {
    ...actual,
    storeToRefs: (store: typeof mockStore) => ({
      activeService: store.activeService,
      loading: store.loading,
      error: store.error,
      ready: store.ready,
      services: store.services,
      dirtyCount: store.dirtyCount,
      isDirty: store.isDirty,
      saving: store.saving,
      lastSavedAt: store.lastSavedAt,
      unreadableSecrets: store.unreadableSecrets,
    }),
  }
})

const toastMock = {
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  warn: vi.fn(),
}
vi.mock('@/composables/useToast', () => ({
  useToast: () => toastMock,
}))

vi.mock('@/composables/useConfirm', () => ({
  useConfirm: () => ({ confirm: confirmMock, choose: chooseMock }),
}))

const promptMock = vi.fn()
vi.mock('@/composables/usePrompt', () => ({
  usePrompt: () => ({ prompt: promptMock }),
}))

vi.mock('@/components/Icon.vue', () => ({
  default: { props: ['name'], template: '<span :data-icon="name" />' },
}))

// 记下 ConfigPage 用 onBeforeRouteLeave 注册的守卫，测试里直接调用它，模拟在应用内离开配置页
type LeaveGuard = (to: unknown, from: unknown) => unknown
let leaveGuard: LeaveGuard | null = null
// 同一个模块只能 mock 一次：useRoute（?service= 直达面板）和 onBeforeRouteLeave（离开前确认）放在一起
vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('vue-router')>()),
  useRoute: () => route,
  onBeforeRouteLeave: (guard: LeaveGuard) => {
    leaveGuard = guard
  },
}))

// ServiceRail 重构后把「重载/导入/导出」按钮放进了它的具名 #toolbar slot。
// 默认 stub（ServiceRail: true）不渲染任何 slot，会让这些按钮在测试 DOM 里消失，
// 故用一个会渲染 toolbar slot 的轻量 stub 替代，保证按钮可被查询到。
const ServiceRailStub = {
  template: '<div class="service-rail-stub"><slot name="toolbar" /></div>',
}

const PANEL_STUBS = {
  ServiceRail: ServiceRailStub,
  DirtyDock: true,
  EmbyPanel: true,
  TmdbPanel: true,
  WebhookPanel: true,
  NotifierPanel: true,
  TelegramPanel: true,
  ForwardPanel: true,
  Cloud115Panel: true,
  RapidPanel: true,
  Cd2Panel: true,
  HdhivePanel: true,
}

describe('ConfigPage', () => {
  // ConfigPage 引着整个配置页（十个面板和各自的原生卡片），第一次 import 要现编译，单跑这个文件就要 2 秒多；
  // 全量并行跑时 CPU 忙，算在第一个用例头上会超过 5 秒的上限。先在这里加载一次（钩子单给 30 秒），
  // 用例里的 import 都走缓存。不能改成文件顶上的静态 import：vi.mock 的工厂要用下面才定义的 mockStore。
  beforeAll(async () => {
    await import('@/features/config/ConfigPage.vue')
  }, 30_000)

  beforeEach(() => {
    vi.clearAllMocks()
    isDirty.value = false
    dirtyCount.value = 0
    mockStore.saving.value = false
    leaveGuard = null
    confirmMock.mockResolvedValue(false)
    chooseMock.mockResolvedValue('dismiss')
    route.query = {}
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  // 关标签页有 beforeunload 拦着；在应用内切到别的页面以前什么都不问，回来时 loadConfig 会用服务器上的
  // 配置覆盖表单，没保存的改动就悄悄没了。
  describe('在应用内离开配置页', () => {
    async function mountPage() {
      const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
      const wrapper = mount(ConfigPage, { attachTo: document.body, global: { stubs: PANEL_STUBS } })
      if (!leaveGuard) throw new Error('ConfigPage 没有注册 onBeforeRouteLeave')
      return { wrapper, guard: leaveGuard }
    }
    const toDashboard = { path: '/dashboard', meta: {} }

    it('没有未保存的改动：直接离开，不问', async () => {
      const { wrapper, guard } = await mountPage()

      expect(await guard(toDashboard, {})).toBe(true)
      expect(confirmMock).not.toHaveBeenCalled()
      wrapper.unmount()
    })

    it('有未保存的改动：先问，选「继续编辑」就留在配置页', async () => {
      const { wrapper, guard } = await mountPage()
      isDirty.value = true
      dirtyCount.value = 2
      confirmMock.mockResolvedValue(false)

      expect(await guard(toDashboard, {})).toBe(false)
      expect(confirmMock).toHaveBeenCalledWith(
        expect.objectContaining({
          title: '离开配置页？',
          message: expect.stringContaining('2 处改动还没保存'),
          danger: true,
        }),
      )
      wrapper.unmount()
    })

    it('有未保存的改动：选「放弃改动并离开」就放行', async () => {
      const { wrapper, guard } = await mountPage()
      isDirty.value = true
      dirtyCount.value = 1
      confirmMock.mockResolvedValue(true)

      expect(await guard(toDashboard, {})).toBe(true)
      wrapper.unmount()
    })

    it('正在保存：不问，保存会等到结果再提示', async () => {
      const { wrapper, guard } = await mountPage()
      isDirty.value = true
      dirtyCount.value = 1
      mockStore.saving.value = true

      expect(await guard(toDashboard, {})).toBe(true)
      expect(confirmMock).not.toHaveBeenCalled()
      wrapper.unmount()
    })

    it('去登录页（登录过期、退出登录）：不问，免得和强制跳转卡住', async () => {
      const { wrapper, guard } = await mountPage()
      isDirty.value = true
      dirtyCount.value = 1

      expect(await guard({ path: '/login', meta: { public: true } }, {})).toBe(true)
      expect(confirmMock).not.toHaveBeenCalled()
      wrapper.unmount()
    })
  })

  it('sets returnValue when there are unsaved changes', async () => {
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: {
        stubs: {
          ServiceRail: ServiceRailStub,
          DirtyDock: true,
          EmbyPanel: true,
          TmdbPanel: true,
          WebhookPanel: true,
          NotifierPanel: true,
          TelegramPanel: true,
          ForwardPanel: true,
          Cloud115Panel: true,
          RapidPanel: true,
          Cd2Panel: true,
          HdhivePanel: true,
        },
      },
    })

    isDirty.value = true
    dirtyCount.value = 1

    const event = new Event('beforeunload', { cancelable: true }) as BeforeUnloadEvent
    window.dispatchEvent(event)

    expect(event.defaultPrevented).toBe(true)

    wrapper.unmount()
  })

  it('asks before reloading config when there are unsaved changes', async () => {
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: {
        stubs: {
          ServiceRail: ServiceRailStub,
          DirtyDock: true,
          EmbyPanel: true,
          TmdbPanel: true,
          WebhookPanel: true,
          NotifierPanel: true,
          TelegramPanel: true,
          ForwardPanel: true,
          Cloud115Panel: true,
          RapidPanel: true,
          Cd2Panel: true,
          HdhivePanel: true,
        },
      },
    })
    mockStore.loadConfig.mockClear()
    isDirty.value = true
    dirtyCount.value = 1
    confirmMock.mockResolvedValue(false)

    await wrapper.get('button[aria-label="重新加载配置"]').trigger('click')

    expect(confirmMock).toHaveBeenCalledWith(
      expect.objectContaining({
        title: '重新加载配置？',
      }),
    )
    expect(mockStore.loadConfig).not.toHaveBeenCalled()

    wrapper.unmount()
  })

  it('does not probe all services automatically on page mount', async () => {
    vi.useFakeTimers()
    try {
      const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
      const wrapper = mount(ConfigPage, {
        attachTo: document.body,
        global: {
          stubs: {
            ServiceRail: ServiceRailStub,
            DirtyDock: true,
            EmbyPanel: true,
            TmdbPanel: true,
            WebhookPanel: true,
            NotifierPanel: true,
            TelegramPanel: true,
            ForwardPanel: true,
            Cloud115Panel: true,
            RapidPanel: true,
            Cd2Panel: true,
            HdhivePanel: true,
          },
        },
      })

      await vi.advanceTimersByTimeAsync(500)

      expect(mockStore.probeAll).not.toHaveBeenCalled()
      // 左侧「通知器」上的死信条数：进页面就读一次，不用先打开通知器面板
      expect(mockStore.refreshDeadletterPending).toHaveBeenCalledTimes(1)

      wrapper.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('uses the import and export glyphs for their matching actions', async () => {
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: {
        stubs: {
          ServiceRail: ServiceRailStub,
          DirtyDock: true,
          EmbyPanel: true,
          TmdbPanel: true,
          WebhookPanel: true,
          NotifierPanel: true,
          TelegramPanel: true,
          ForwardPanel: true,
          Cloud115Panel: true,
          RapidPanel: true,
          Cd2Panel: true,
          HdhivePanel: true,
        },
      },
    })

    expect(wrapper.get('button[aria-label="导入配置"] [data-icon]').attributes('data-icon')).toBe(
      'import',
    )
    expect(wrapper.get('button[aria-label="导出配置"] [data-icon]').attributes('data-icon')).toBe(
      'export',
    )

    wrapper.unmount()
  })

  it('含密钥导出必须设口令：留空不发请求，说清原因', async () => {
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: { stubs: { ServiceRail: ServiceRailStub, DirtyDock: true, EmbyPanel: true } },
    })
    chooseMock.mockResolvedValue('ok')
    promptMock.mockResolvedValue('   ')

    await wrapper.get('button[aria-label="导出配置"]').trigger('click')
    await new Promise((r) => setTimeout(r, 0))

    // 后端对含密钥、无口令回 400；前端先拦下，提示里不再说「留空则明文导出」
    expect(mockStore.api.migration.export).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith('导出失败：含密钥导出必须设置口令')
    const promptText = JSON.stringify(promptMock.mock.calls[0]?.[0] ?? {})
    expect(promptText).not.toContain('留空则不加密')

    wrapper.unmount()
  })

  it('导出弹窗点 × 或按 Esc 关掉：什么都不导出', async () => {
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: { stubs: { ServiceRail: ServiceRailStub, DirtyDock: true, EmbyPanel: true } },
    })
    chooseMock.mockResolvedValue('dismiss')

    await wrapper.get('button[aria-label="导出配置"]').trigger('click')
    await new Promise((r) => setTimeout(r, 0))

    expect(mockStore.api.migration.export).not.toHaveBeenCalled()
    expect(promptMock).not.toHaveBeenCalled()
    // 文案说的按钮要和弹窗里真有的按钮对得上
    const message = String(chooseMock.mock.calls[0]?.[0]?.message ?? '')
    expect(message).toContain('仅脱敏导出')
    expect(message).not.toContain('「取消」')

    wrapper.unmount()
  })

  it('点「仅脱敏导出」：不要口令，导出不含密钥的版本', async () => {
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: { stubs: { ServiceRail: ServiceRailStub, DirtyDock: true, EmbyPanel: true } },
    })
    chooseMock.mockResolvedValue('cancel')
    mockStore.api.migration.export.mockResolvedValue({ payload: {}, encrypted: false })
    const createUrl = vi.fn(() => 'blob:x')
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() })

    await wrapper.get('button[aria-label="导出配置"]').trigger('click')
    await new Promise((r) => setTimeout(r, 0))

    expect(promptMock).not.toHaveBeenCalled()
    expect(mockStore.api.migration.export).toHaveBeenCalledWith({ include_secrets: false })
    expect(createUrl).toHaveBeenCalled()

    wrapper.unmount()
  })

  it('opens the service panel named in ?service= and ignores unknown ids', async () => {
    route.query = { service: 'rapid' }
    const ConfigPage = (await import('@/features/config/ConfigPage.vue')).default
    const wrapper = mount(ConfigPage, {
      attachTo: document.body,
      global: {
        stubs: {
          ServiceRail: ServiceRailStub,
          DirtyDock: true,
          EmbyPanel: true,
          TmdbPanel: true,
          WebhookPanel: true,
          NotifierPanel: true,
          TelegramPanel: true,
          ForwardPanel: true,
          Cloud115Panel: true,
          RapidPanel: true,
          Cd2Panel: true,
          HdhivePanel: true,
        },
      },
    })
    expect(mockStore.setActiveService).toHaveBeenCalledWith('rapid')

    // 已在配置页时再次跳转（只换参数、不重新挂载）也要跟着切
    route.query = { service: 'cloud115' }
    await nextTick()
    expect(mockStore.setActiveService).toHaveBeenLastCalledWith('cloud115')

    mockStore.setActiveService.mockClear()
    route.query = { service: 'not-a-service' }
    await nextTick()
    expect(mockStore.setActiveService).not.toHaveBeenCalled()

    wrapper.unmount()
  })
})
