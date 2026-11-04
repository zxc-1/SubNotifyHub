import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

// 接线契约：导入进度浮岛只挂在需登录的页面（外壳 + 改密页）。登录页挂上它就会请求
// /admin/crawler/api/import/jobs/active，未登录必然 401，控制台报错。

const route = vi.hoisted(() => ({ name: 'login', query: {}, meta: {} as Record<string, unknown> }))
const active = vi.hoisted(() => vi.fn())
// 顶栏「刷新」在别的页面不该触发抓取页的加载与任务推送订阅
const tasksList = vi.hoisted(() => vi.fn())
const postersList = vi.hoisted(() => vi.fn())
const wsSubscribe = vi.hoisted(() => vi.fn(() => vi.fn()))

vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  RouterLink: { name: 'RouterLink', template: '<a><slot /></a>' },
}))

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: reactive({ connected: true, degraded: false }),
    subscribe: wsSubscribe,
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => ({
    imports: { active },
    meta: vi.fn(),
    posters: { list: postersList, sections: vi.fn() },
    tasks: { list: tasksList },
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
    tasksList.mockReset()
    tasksList.mockResolvedValue([])
    postersList.mockReset()
    postersList.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 28 })
    wsSubscribe.mockClear()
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

  // 浮岛在每个登录后的页面都会建抓取 store；在仪表盘、配置页点顶栏「刷新」不能顺带拉海报墙、
  // 任务列表，也不能因此订阅任务推送（之后每个 run 的开始 / 结束都会在这些页面拉一遍）
  it('在别的页面点顶栏「刷新」不加载抓取页的数据，也不订阅任务推送', async () => {
    const wrapper = await mountApp({ title: '首页' })
    await flushPromises()
    const { useAppStore } = await import('@/stores/app')

    useAppStore().triggerRefresh()
    await flushPromises()

    expect(tasksList).not.toHaveBeenCalled()
    expect(postersList).not.toHaveBeenCalled()
    expect(wsSubscribe).not.toHaveBeenCalledWith('crawler.tasks', expect.anything())
    wrapper.unmount()
  })
})
