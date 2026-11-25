// 媒体管理共享外壳：大号模块 tab 兼作页面标题，热榜追加二级分段，actions / stats 由各页注入。

import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

// 页头自取的「秒传进行中」快照；测试里直接控制它
const activityRapid = ref(false)
const refresh = vi.fn().mockResolvedValue(undefined)
vi.mock('@/features/media/useMediaActivity', () => ({
  useMediaActivity: () => ({ rapid: activityRapid, refresh }),
}))

const { default: MediaShell } = await import('@/features/media/components/MediaShell.vue')

const Stub = { template: '<div />' }

async function mountAt(path: string, props: Record<string, unknown> = {}, slots: Record<string, string> = {}) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/admin/dedup', '/admin/dedup/monitor', '/admin/hotlist', '/admin/hotlist/builtins', '/admin/hotlist/defaults', '/admin/rapid'].map(
      (p) => ({ path: p, component: Stub }),
    ),
  })
  await router.push(path)
  await router.isReady()
  return mount(MediaShell, { props, slots, global: { plugins: [router] } })
}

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

    const rapidTab = wrapper.findAll('.media-tabs-primary a').find((t) => t.text().startsWith('秒传任务'))!
    expect(rapidTab.find('.media-tab-live').exists()).toBe(true)
    expect(rapidTab.find('.sr-only').text()).toBe('有进行中的任务')
    const dedupTab = wrapper.findAll('.media-tabs-primary a').find((t) => t.text().startsWith('重复清理'))!
    expect(dedupTab.find('.media-tab-live').exists()).toBe(false)
    activityRapid.value = false
  })

  it('其他子页也能看到秒传进行中：页头挂载时自取计数快照', async () => {
    activityRapid.value = true
    refresh.mockClear()
    const wrapper = await mountAt('/admin/hotlist')

    expect(refresh).toHaveBeenCalledTimes(1)
    const rapidTab = wrapper.findAll('.media-tabs-primary a').find((t) => t.text().startsWith('秒传任务'))!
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
      { actions: '<button class="x-action">新建转存</button>', stats: '<div class="x-stats">17</div>' },
    )

    expect(wrapper.find('.media-head-actions .x-action').exists()).toBe(true)
    expect(wrapper.find('.x-stats').exists()).toBe(true)
  })
})
