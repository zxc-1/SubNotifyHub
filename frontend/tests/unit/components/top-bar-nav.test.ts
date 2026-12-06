import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

// 顶栏按原生媒体后端能力表切换导航：不可用时和原来一样，可用时拆成「媒体 / 任务」
const route = { path: '/admin/rapid' }
const push = vi.fn()
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => ({ push }) }))
// 命令面板：记下顶栏注册的全局命令和撤销函数
const registered: Array<{ id: string; action: () => unknown }> = []
const unregister = vi.fn()
const registerGlobal = vi.fn((cmds: Array<{ id: string; action: () => unknown }>) => {
  registered.push(...cmds)
  return unregister
})
vi.mock('@/composables/useCmdPalette', () => ({
  useCmdPalette: () => ({ open: vi.fn(), registerGlobal }),
}))
vi.mock('@/features/auth/api', () => ({ useAuthApi: () => ({ logout: vi.fn() }) }))

const capabilities = vi.fn()
const health = vi.fn()
vi.mock('@/api/media/system', () => ({
  tryUseMediaSystemApi: () => ({ capabilities, health }),
}))

const { default: TopBar } = await import('@/components/TopBar.vue')
const { _resetMediaJobActivityForTest } = await import('@/features/media/useMediaJobActivity')
const { ApiError } = await import('@/api/errors')

const RouterLinkStub = {
  props: ['to'],
  template: '<a :href="to" :class="$attrs.class"><slot /></a>',
}

async function mountTopBar() {
  const wrapper = mount(TopBar, {
    global: { stubs: { RouterLink: RouterLinkStub, 'router-link': RouterLinkStub } },
  })
  await flushPromises()
  return wrapper
}

describe('TopBar · 主导航', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    capabilities.mockReset()
    health.mockReset()
    health.mockResolvedValue({ job_counts: {} })
    _resetMediaJobActivityForTest()
    registered.length = 0
    registerGlobal.mockClear()
    unregister.mockClear()
    push.mockClear()
  })

  it('后端没有原生接口（404）时导航和原来一样', async () => {
    capabilities.mockRejectedValue(new ApiError('Not Found', 404, 'NOT_FOUND'))
    const wrapper = await mountTopBar()
    const links = wrapper.findAll('#mainNav a')
    expect(links.map((a) => a.text())).toEqual(['首页', '媒体管理', 'NSFW', '配置'])
    expect(wrapper.find('#mainNav a.active').text()).toBe('媒体管理')
    wrapper.unmount()
  })

  it('原生后端可用时顶栏是「首页 · 媒体 · 任务 · NSFW · 配置」，秒传页高亮「任务」', async () => {
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
    const wrapper = await mountTopBar()
    const links = wrapper.findAll('#mainNav a')
    expect(links.map((a) => a.text())).toEqual(['首页', '媒体', '任务', 'NSFW', '配置'])
    expect(links.find((a) => a.text() === '任务')?.attributes('href')).toBe('/admin/tasks')
    expect(wrapper.find('#mainNav a.active').text()).toBe('任务')
    wrapper.unmount()
  })

  it('原生可用时命令面板多一条「打开任务中心」，卸载顶栏时撤掉', async () => {
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
    const wrapper = await mountTopBar()
    const command = registered.find((c) => c.id === 'go-tasks')
    expect(command).toBeDefined()
    command?.action()
    expect(push).toHaveBeenCalledWith('/admin/tasks')
    wrapper.unmount()
    expect(unregister).toHaveBeenCalledTimes(1)
  })

  it('原生可用且有任务在跑时，「任务」上亮进行中小圆点；「媒体」不亮', async () => {
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
    health.mockResolvedValue({ job_counts: { running: 1 } })
    const wrapper = await mountTopBar()
    const links = wrapper.findAll('#mainNav a')
    const tasks = links.find((a) => a.text().startsWith('任务'))
    expect(tasks?.find('.nav-live').exists()).toBe(true)
    expect(
      links
        .find((a) => a.text() === '媒体')
        ?.find('.nav-live')
        .exists(),
    ).toBe(false)
    wrapper.unmount()
  })

  it('原生订阅可用时「媒体」默认进订阅；命令面板多打开订阅 / 设置 / 智能目录、新建订阅、运行全部', async () => {
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'native',
      features: { subscriptions: { available: true, reason: null, actions: [] } },
    })
    const wrapper = await mountTopBar()
    const media = wrapper.findAll('#mainNav a').find((a) => a.text() === '媒体')
    expect(media?.attributes('href')).toBe('/admin/subscriptions')
    const ids = registered.map((c) => c.id)
    const commands = [
      'go-subscriptions',
      'go-subscription-settings',
      'go-smart-dirs',
      'new-subscription',
      'run-all-subscriptions',
    ]
    expect(ids).toEqual(expect.arrayContaining(commands))
    for (const id of commands) registered.find((c) => c.id === id)?.action()
    expect(push.mock.calls.map(([to]) => to)).toEqual([
      '/admin/subscriptions',
      '/admin/subscriptions/settings',
      '/admin/subscriptions/smart-dirs',
      '/admin/subscriptions?new=1',
      '/admin/subscriptions?runAll=1',
    ])
    wrapper.unmount()
    expect(unregister).toHaveBeenCalledTimes(2)
  })

  it('STRM 可用时命令面板多四个 STRM 子页的入口；不可用时没有', async () => {
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'native',
      features: { strm: { available: true, reason: null, actions: [] } },
    })
    const wrapper = await mountTopBar()
    const commands = ['go-strm', 'go-strm-artifacts', 'go-strm-share', 'go-strm-settings']
    expect(registered.map((c) => c.id)).toEqual(expect.arrayContaining(commands))
    for (const id of commands) registered.find((c) => c.id === id)?.action()
    expect(push.mock.calls.map(([to]) => to)).toEqual([
      '/admin/strm',
      '/admin/strm/artifacts',
      '/admin/strm/share-playback',
      '/admin/strm/settings',
    ])
    wrapper.unmount()
    registered.length = 0
    setActivePinia(createPinia())
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'native',
      features: { strm: { available: false, reason: 'PATH_OUTSIDE_ALLOWED_ROOT', actions: [] } },
    })
    const off = await mountTopBar()
    expect(registered.some((c) => c.id.startsWith('go-strm'))).toBe(false)
    off.unmount()
  })

  it('订阅仍由 MediaHelp 管理时只给三个打开的入口；没有原生订阅时都不给、「媒体」进重复清理', async () => {
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'mediahelp',
      features: { subscriptions: { available: true, reason: null, actions: [] } },
    })
    const wrapper = await mountTopBar()
    const ids = registered.map((c) => c.id)
    // 订阅归 MediaHelp 管时设置只读、智能目录照样能改，两个入口都留着
    expect(ids).toEqual(
      expect.arrayContaining(['go-subscriptions', 'go-subscription-settings', 'go-smart-dirs']),
    )
    expect(ids).not.toContain('new-subscription')
    expect(ids).not.toContain('run-all-subscriptions')
    wrapper.unmount()
    registered.length = 0
    setActivePinia(createPinia())
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
    const v = await mountTopBar()
    expect(registered.some((c) => c.id.includes('subscription'))).toBe(false)
    expect(
      v
        .findAll('#mainNav a')
        .find((a) => a.text() === '媒体')
        ?.attributes('href'),
    ).toBe('/admin/dedup')
    v.unmount()
  })

  it('原生不可用时不加这条命令', async () => {
    capabilities.mockRejectedValue(new ApiError('Not Found', 404, 'NOT_FOUND'))
    const wrapper = await mountTopBar()
    expect(registered.some((c) => c.id === 'go-tasks')).toBe(false)
    wrapper.unmount()
  })
})
