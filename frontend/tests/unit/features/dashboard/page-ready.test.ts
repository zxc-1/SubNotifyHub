import { mount, flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { nextTick } from 'vue'

let resolveLoadAll: (() => void) | null = null

const mockStore = {
  stats: { data: null, loading: true },
  services: { data: null, loading: true },
  hotlist: { data: null, loading: true },
  recent: { data: null, loading: true },
  chart: { data: null, loading: true },
  home: { data: null, loading: true },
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
  })

  it('does not reveal empty zero dashboard before the first loadAll finishes', async () => {
    const DashboardPage = (await import('@/features/dashboard/DashboardPage.vue')).default

    const wrapper = mount(DashboardPage, {
      global: {
        stubs: {
          ServiceCard: true,
          HotlistMini: true,
          RecentList: true,
          TrendBar: true,
          LibraryDonut: true,
        },
      },
    })

    await nextTick()

    expect(wrapper.classes()).not.toContain('is-ready')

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

})
