import { mount, flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { nextTick } from 'vue'
import type { DashboardHome, DashboardRecent } from '@/features/dashboard/api'

let resolveLoadAll: (() => void) | null = null

const mockStore = {
  stats: { data: null, loading: true },
  services: { data: null, loading: true },
  hotlist: { data: null, loading: true },
  recent: { data: null as DashboardRecent | null, loading: true },
  chart: { data: null, loading: true },
  home: { data: null as DashboardHome | null, loading: true },
  chartRange: 'week',
  loadAll: vi.fn(
    () =>
      new Promise<void>((resolve) => {
        resolveLoadAll = resolve
      }),
  ),
  refreshServices: vi.fn(),
  setChartRange: vi.fn(),
  dispose: vi.fn(),
}

vi.mock('@/features/dashboard/store', () => ({
  useDashboardStore: () => mockStore,
}))

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    cycleAccent: vi.fn(),
  }),
}))

// 首页「媒体后端」卡片：默认原生后端不可用，不显示
const mediaCard = vi.hoisted(() => ({ visible: false, refresh: vi.fn() }))
vi.mock('@/features/dashboard/mediaBackend', async () => {
  const { computed, ref } = await import('vue')
  return {
    useMediaBackendCard: () => ({
      visible: computed(() => mediaCard.visible),
      state: ref({ status: 'online', detail: '运行中' }),
      refresh: mediaCard.refresh,
    }),
  }
})

describe('DashboardPage ready state', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    resolveLoadAll = null
    mockStore.loadAll.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          resolveLoadAll = resolve
        }),
    )
    mockStore.recent.data = null
    mockStore.home.data = null
  })

  it('reveals the dashboard immediately while loadAll continues in background', async () => {
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default

    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          RouterLink: true,
          ServiceCard: true,
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })

    await nextTick()

    expect(wrapper.classes()).toContain('is-ready')

    resolveLoadAll?.()
    await flushPromises()

    expect(wrapper.classes()).toContain('is-ready')
  })

  it('links recent view-all to the ingest monitor instead of dedup groups', async () => {
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default

    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          RouterLink: { props: ['to'], template: '<a :href="String(to)"><slot /></a>' },
          ServiceCard: true,
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })

    await nextTick()

    expect(wrapper.get('#recentViewAllLink').attributes('href')).toBe('/admin/dedup/monitor')
  })

  it('原生后端可用时多一张「媒体后端」卡，点进任务中心；刷新服务状态时一起刷新', async () => {
    mediaCard.visible = true
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default
    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          RouterLink: { props: ['to'], template: '<a :href="String(to)"><slot /></a>' },
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })
    await nextTick()
    const link = wrapper.get('[data-test="media-backend-card"]')
    expect(link.attributes('href')).toBe('/admin/tasks')
    expect(link.text()).toContain('媒体后端')
    expect(link.text()).toContain('运行中')
    await wrapper.get('#btnRefreshServices').trigger('click')
    expect(mediaCard.refresh).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    mediaCard.visible = false
  })

  it('原生后端不可用时没有「媒体后端」卡', async () => {
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default
    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          RouterLink: true,
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })
    await nextTick()
    expect(wrapper.find('[data-test="media-backend-card"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('names the shared bridge without claiming its clients were health checked', async () => {
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default
    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          RouterLink: true,
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })

    const bridge = wrapper
      .findAll('.service-poster')
      .find((card) => card.find('.forward-icon').exists())!
    expect(bridge.get('.service-poster-name').text()).toBe('Forward / Rex 订阅桥')
    expect(wrapper.text()).toContain('客户端连接请分别在 Forward / Rex 中验证')
    expect(bridge.text()).not.toContain('已检测')
    wrapper.unmount()
  })

  it('never fills discovery or watching panels from recent items or placeholder rows', async () => {
    mockStore.recent.data = {
      ok: true,
      source: 'emby',
      items: [
        {
          id: 'series-1',
          display_title: '凡人修仙传',
          episode_label: 'S01E01-S01E17 / S01E182',
          media_type: 'episode',
          added_at: new Date().toISOString(),
        },
      ],
    }
    mockStore.home.data = {
      featured_pick: { name: '--', desc: '' },
      upcoming_items: [{ name: '--', time_label: '--', is_today: false }],
      watching_items: [{ name: '--', progress: 0, ep_label: '' }],
      push_items: [{ text: '真实推送记录', ago: '刚刚' }],
      poster_wall_urls: [],
    }
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default

    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          RouterLink: true,
          ServiceCard: true,
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })

    await nextTick()

    expect(wrapper.find('.featured-pick').exists()).toBe(false)
    expect(wrapper.findAll('.upcoming-row')).toHaveLength(0)
    expect(wrapper.findAll('.watching-row')).toHaveLength(0)
    expect(wrapper.text()).not.toContain('凡人修仙传')
    expect(wrapper.text()).not.toContain('--')
  })
})
