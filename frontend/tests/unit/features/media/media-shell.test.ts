// 媒体管理共享外壳：大号模块 tab 兼作页面标题，热榜追加二级分段，actions / stats 由各页注入。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

// 页头自取的「秒传进行中」快照；测试里直接控制它
const activityRapid = ref(false)
const refresh = vi.fn().mockResolvedValue(undefined)
vi.mock('@/features/media/useMediaActivity', () => ({
  useMediaActivity: () => ({ rapid: activityRapid, refresh }),
}))

// 原生媒体后端能力表；默认没有原生后端（接口 404），导航保持原样
const capabilities = vi.fn()
const health = vi.fn()
vi.mock('@/api/media/system', () => ({
  tryUseMediaSystemApi: () => ({ capabilities, health }),
}))

const { default: MediaShell } = await import('@/features/media/components/MediaShell.vue')
const { _resetMediaJobActivityForTest } = await import('@/features/media/useMediaJobActivity')
const { ApiError } = await import('@/api/errors')

const Stub = { template: '<div />' }

async function mountAt(
  path: string,
  props: Record<string, unknown> = {},
  slots: Record<string, string> = {},
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      '/admin/dedup',
      '/admin/dedup/monitor',
      '/admin/hotlist',
      '/admin/hotlist/builtins',
      '/admin/hotlist/defaults',
      '/admin/rapid',
      '/admin/tasks',
      '/admin/tasks/deliveries',
      '/admin/tasks/settings',
      '/admin/subscriptions',
      '/admin/subscriptions/settings',
      '/admin/subscriptions/:id',
    ].map((p) => ({ path: p, component: Stub })),
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(MediaShell, { props, slots, global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  setActivePinia(createPinia())
  activityRapid.value = false
  capabilities.mockReset()
  capabilities.mockRejectedValue(new ApiError('Not Found', 404, 'NOT_FOUND'))
  health.mockReset()
  health.mockResolvedValue({ job_counts: {} })
  _resetMediaJobActivityForTest()
})

describe('MediaShell · 原生订阅可用', () => {
  it('媒体组第一个标签是「订阅」，详情页也亮它', async () => {
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'native',
      features: { subscriptions: { available: true, reason: null, actions: [] } },
    })
    const wrapper = await mountAt('/admin/subscriptions/sub_1')
    expect(wrapper.findAll('.media-tabs-primary a').map((t) => t.text())).toEqual([
      '订阅',
      '榜单',
      '重复清理',
      '入库监控',
    ])
    expect(wrapper.find('.media-tabs-primary a.is-current').text()).toBe('订阅')
    // 详情页有自己的返回链接，不显示「订阅 / 设置」
    expect(wrapper.find('.media-subnav').exists()).toBe(false)
  })

  it('订阅列表、设置、智能目录页显示二级分段', async () => {
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'native',
      features: { subscriptions: { available: true, reason: null, actions: [] } },
    })
    const wrapper = await mountAt('/admin/subscriptions/settings')
    expect(wrapper.find('.media-subnav').attributes('aria-label')).toBe('订阅子页面')
    expect(wrapper.findAll('.media-subnav a').map((t) => t.text())).toEqual([
      '订阅',
      '设置',
      '智能目录',
    ])
    expect(wrapper.find('.media-subnav a[aria-current="page"]').text()).toBe('设置')
    expect(wrapper.find('.media-tabs-primary a[aria-current="page"]').text()).toBe('订阅')
    const list = await mountAt('/admin/subscriptions')
    expect(list.find('.media-subnav a[aria-current="page"]').text()).toBe('订阅')
    const dirs = await mountAt('/admin/subscriptions/smart-dirs')
    expect(dirs.find('.media-subnav a[aria-current="page"]').text()).toBe('智能目录')

    // STRM 可用时排在订阅后面，STRM 页有自己的四个子页
    capabilities.mockResolvedValue({
      enabled: true,
      subscription_backend: 'native',
      features: {
        subscriptions: { available: true, reason: null, actions: [] },
        strm: { available: true, reason: null, actions: [] },
      },
    })
    setActivePinia(createPinia())
    const strm = await mountAt('/admin/strm/settings')
    expect(strm.findAll('.media-tabs-primary a').map((t) => t.text())).toEqual([
      '订阅',
      'STRM',
      '榜单',
      '重复清理',
      '入库监控',
    ])
    expect(strm.find('.media-tabs-primary a[aria-current="page"]').text()).toBe('STRM')
    expect(strm.find('.media-subnav').attributes('aria-label')).toBe('STRM 子页面')
    expect(strm.findAll('.media-subnav a').map((t) => t.text())).toEqual([
      '任务',
      '产物',
      '分享播放',
      '设置',
    ])
    expect(strm.find('.media-subnav a[aria-current="page"]').text()).toBe('设置')

    // 原生订阅不可用时没有这一组
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
    setActivePinia(createPinia())
    const off = await mountAt('/admin/subscriptions/settings')
    expect(off.find('.media-subnav').exists()).toBe(false)
  })
})

describe('MediaShell · 原生后端可用', () => {
  beforeEach(() => {
    capabilities.mockResolvedValue({ enabled: true, subscription_backend: 'native', features: {} })
  })

  it('媒体组：榜单 / 重复清理 / 入库监控，榜单二级分段改名', async () => {
    const wrapper = await mountAt('/admin/hotlist/builtins')
    expect(wrapper.findAll('.media-tabs-primary a').map((t) => t.text())).toEqual([
      '榜单',
      '重复清理',
      '入库监控',
    ])
    expect(wrapper.find('.media-tabs-primary').attributes('aria-label')).toBe('媒体')
    expect(wrapper.findAll('.media-subnav a').map((t) => t.text())).toEqual([
      '已订榜单',
      '发现榜单',
      '默认规则',
    ])
  })

  it('任务组：任务中心 / 秒传；秒传的进行中小圆点照旧', async () => {
    activityRapid.value = true
    const wrapper = await mountAt('/admin/rapid', { live: { tasks: true } })
    const tabs = wrapper.findAll('.media-tabs-primary a')
    expect(tabs.map((t) => t.text().replace('有进行中的任务', '').trim())).toEqual([
      '任务中心',
      '秒传',
    ])
    expect(wrapper.find('.media-tabs-primary').attributes('aria-label')).toBe('任务')
    expect(tabs[0].find('.media-tab-live').exists()).toBe(true)
    expect(tabs[1].find('.media-tab-live').exists()).toBe(true)
    expect(wrapper.find('.media-tabs-primary a[aria-current="page"]').text()).toContain('秒传')
  })

  it('没传 live.tasks 的页面（例如秒传页）按 /health 的任务计数点亮「任务中心」', async () => {
    health.mockResolvedValue({ job_counts: { running: 2 } })
    const wrapper = await mountAt('/admin/rapid')
    const tabs = wrapper.findAll('.media-tabs-primary a')
    expect(tabs[0].find('.media-tab-live').exists()).toBe(true)
  })

  it('任务中心下显示「调度台 / 投递记录 / 设置」二级分段，秒传页不显示', async () => {
    const wrapper = await mountAt('/admin/tasks/deliveries')
    expect(wrapper.find('.media-subnav').attributes('aria-label')).toBe('任务中心子页面')
    expect(wrapper.findAll('.media-subnav a').map((t) => t.text())).toEqual([
      '调度台',
      '投递记录',
      '设置',
    ])
    expect(wrapper.find('.media-subnav a[aria-current="page"]').text()).toBe('投递记录')
    expect(wrapper.find('.media-tabs-primary a[aria-current="page"]').text()).toContain('任务中心')

    const rapid = await mountAt('/admin/rapid')
    expect(rapid.find('.media-subnav').exists()).toBe(false)
  })
})

describe('MediaShell', () => {
  it('四个模块 tab 在 .media-tabs-primary 里，当前模块带 aria-current', async () => {
    const wrapper = await mountAt('/admin/dedup/monitor')

    const tabs = wrapper.findAll('.media-tabs-primary a')
    expect(tabs.map((t) => t.text())).toEqual(['重复清理', '入库监控', '热榜订阅', '秒传任务'])
    const current = tabs.filter((t) => t.attributes('aria-current') === 'page')
    expect(current.map((t) => t.text())).toEqual(['入库监控'])
  })

  it('只有热榜模块显示二级分段，并标出当前子页', async () => {
    const dedup = await mountAt('/admin/dedup')
    expect(dedup.find('.media-subnav').exists()).toBe(false)

    const hotlist = await mountAt('/admin/hotlist/builtins')
    const sub = hotlist.findAll('.media-subnav a')
    expect(sub.map((t) => t.text())).toEqual(['我的订阅', '发现榜单', '新订阅默认规则'])
    expect(hotlist.find('.media-subnav a[aria-current="page"]').text()).toBe('发现榜单')
    // 一级 tab 「热榜订阅」在子页上也算当前模块
    expect(hotlist.find('.media-tabs-primary a[aria-current="page"]').text()).toBe('热榜订阅')
  })

  it('有进行中的任务时对应 tab 带呼吸点和读屏文字', async () => {
    const wrapper = await mountAt('/admin/dedup', { live: { rapid: true } })

    const rapidTab = wrapper
      .findAll('.media-tabs-primary a')
      .find((t) => t.text().startsWith('秒传任务'))!
    expect(rapidTab.find('.media-tab-live').exists()).toBe(true)
    expect(rapidTab.find('.sr-only').text()).toBe('有进行中的任务')
    const dedupTab = wrapper
      .findAll('.media-tabs-primary a')
      .find((t) => t.text().startsWith('重复清理'))!
    expect(dedupTab.find('.media-tab-live').exists()).toBe(false)
    activityRapid.value = false
  })

  it('其他子页也能看到秒传进行中：页头挂载时自取计数快照', async () => {
    activityRapid.value = true
    refresh.mockClear()
    const wrapper = await mountAt('/admin/hotlist')

    expect(refresh).toHaveBeenCalledTimes(1)
    const rapidTab = wrapper
      .findAll('.media-tabs-primary a')
      .find((t) => t.text().startsWith('秒传任务'))!
    expect(rapidTab.find('.media-tab-live').exists()).toBe(true)
  })

  it('页面传入的实时状态优先于快照（秒传页任务全部结束时立即熄灭）', async () => {
    activityRapid.value = true
    const wrapper = await mountAt('/admin/rapid', { live: { rapid: false } })

    expect(wrapper.find('.media-tab-live').exists()).toBe(false)
  })

  it('actions 与 stats 插槽由页面注入', async () => {
    activityRapid.value = false
    const wrapper = await mountAt(
      '/admin/rapid',
      {},
      {
        actions: '<button class="x-action">新建转存</button>',
        stats: '<div class="x-stats">17</div>',
      },
    )

    expect(wrapper.find('.media-head-actions .x-action').exists()).toBe(true)
    expect(wrapper.find('.x-stats').exists()).toBe(true)
  })
})
