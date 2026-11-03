import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

// 接线契约：导入进度浮岛只挂在需登录的页面（外壳 + 改密页）。登录页挂上它就会请求
// /admin/crawler/api/import/jobs/active，未登录必然 401，控制台报错。

const route = vi.hoisted(() => ({ name: 'login', query: {}, meta: {} as Record<string, unknown> }))
const active = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  RouterLink: { name: 'RouterLink', template: '<a><slot /></a>' },
}))

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: reactive({ connected: true, degraded: false }),
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => ({
    imports: { active },
    meta: vi.fn(),
    posters: {},
    tasks: {},
    dash: {},
    stats: {},
    settings: {},
  }),
}))

async function mountApp(meta: Record<string, unknown>) {
  route.meta = meta
  const App = (await import('@/App.vue')).default
  return mount(App, {
    global: {
      stubs: {
        TopBar: true,
        GlobalBackground: true,
        SparkField: true,
        CmdPalette: true,
        ConfirmDialog: true,
        PromptDialog: true,
        ToastStack: true,
        RouterView: true,
        teleport: true,
      },
    },
    attachTo: document.body,
  })
}

describe('App · ImportDock 只挂在需登录的页面', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    active.mockReset()
    active.mockResolvedValue({ active: false, job: null })
    vi.stubGlobal(
      'matchMedia',
      vi.fn((q: string) => ({
        matches: false,
        media: q,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
        dispatchEvent: vi.fn(),
        onchange: null,
      })),
    )
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('登录页（blank 布局）不挂导入浮岛，也不请求 import/jobs/active', async () => {
    const wrapper = await mountApp({ public: true, layout: 'blank' })
    await flushPromises()

    expect(active).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('改密页（blank 布局但需登录）也挂导入浮岛，进行中的导入不会在这一页消失', async () => {
    const wrapper = await mountApp({ layout: 'blank', title: '修改密码' })
    await flushPromises()

    expect(active).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('登录后的外壳照常挂导入浮岛，并接回进行中的导入', async () => {
    const wrapper = await mountApp({})
    await flushPromises()

    expect(active).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
})
