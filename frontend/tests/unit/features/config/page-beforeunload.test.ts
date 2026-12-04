import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, reactive, ref } from 'vue'

const isDirty = ref(false)
const dirtyCount = ref(0)
const confirmMock = vi.fn()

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
vi.mock('vue-router', () => ({ useRoute: () => route }))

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
  useConfirm: () => ({ confirm: confirmMock }),
}))

const promptMock = vi.fn()
vi.mock('@/composables/usePrompt', () => ({
  usePrompt: () => ({ prompt: promptMock }),
}))

vi.mock('@/components/Icon.vue', () => ({
  default: { props: ['name'], template: '<span :data-icon="name" />' },
}))

// ServiceRail 重构后把「重载/导入/导出」按钮放进了它的具名 #toolbar slot。
// 默认 stub（ServiceRail: true）不渲染任何 slot，会让这些按钮在测试 DOM 里消失，
// 故用一个会渲染 toolbar slot 的轻量 stub 替代，保证按钮可被查询到。
const ServiceRailStub = {
  template: '<div class="service-rail-stub"><slot name="toolbar" /></div>',
}

describe('ConfigPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    isDirty.value = false
    dirtyCount.value = 0
    confirmMock.mockResolvedValue(false)
    route.query = {}
  })

  afterEach(() => {
    document.body.innerHTML = ''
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
    confirmMock.mockResolvedValue(true)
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
