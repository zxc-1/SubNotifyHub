import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { nextTick, reactive } from 'vue'

const api = {
  scan: {
    active: vi.fn(),
    status: vi.fn(),
    start: vi.fn(),
    cancel: vi.fn(),
    pause: vi.fn(),
    resume: vi.fn(),
  },
  groups: { list: vi.fn(), detail: vi.fn() },
  files: {
    detail: vi.fn(),
    recommend: vi.fn(),
    clean: vi.fn(),
    thumbnailUrl: vi.fn((fileId: string) => `/thumb/${fileId}`),
  },
  clean: { preview: vi.fn(), execute: vi.fn(), batch: vi.fn() },
  monitor: {
    config: vi.fn(),
    saveConfig: vi.fn(),
    logs: vi.fn(),
    logDetail: vi.fn(),
    keepNew: vi.fn(),
    keepOld: vi.fn(),
    merge: vi.fn(),
    ignore: vi.fn(),
    logsBatch: vi.fn(),
  },
  templates: { list: vi.fn(), active: vi.fn(), setActive: vi.fn(), save: vi.fn(), remove: vi.fn() },
}

vi.mock('@/features/dedup/api', () => ({ useDedupApi: () => api }))
vi.mock('@/stores/app', () => ({
  useAppStore: () => ({ markSynced: vi.fn(), onRefresh: vi.fn(() => vi.fn()) }),
}))
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: reactive({ connected: true, degraded: false }),
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

const { useDedupStore } = await import('@/features/dedup/store')
const GroupGrid = (await import('@/features/dedup/components/GroupGrid.vue')).default

describe('GroupGrid rendering', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('uses a page size divisible by the rendered card columns', async () => {
    const resizeCallbacks: Array<() => void> = []
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: () => void) {
          resizeCallbacks.push(callback)
        }
        observe() {}
        disconnect() {}
      },
    )
    vi.stubGlobal('getComputedStyle', () => ({
      gridTemplateColumns: '220px 220px 220px 220px 220px 220px 220px',
    }))
    const store = useDedupStore()
    const setPageSize = vi.spyOn(store, 'setGroupsPageSize')

    mount(GroupGrid)
    resizeCallbacks.forEach((callback) => callback())
    await nextTick()

    expect(setPageSize).toHaveBeenCalledWith(49)
  })

  it('renders every group from the server-paginated page', () => {
    const store = useDedupStore()
    store.groups.items = Array.from({ length: 50 }, (_, index) => ({
      group_id: `g-${index}`,
      file_count: 2,
      total_size: 200,
      reclaimable_size: 100,
      representative_title: `Episode ${index}`,
      poster_url: `/poster/${index}`,
    }))
    store.groups.total = 1071

    const wrapper = mount(GroupGrid)

    expect(wrapper.findAll('.dedup-group-card')).toHaveLength(50)
  })

  it('shows the episode marker prominently on series cards', () => {
    const store = useDedupStore()
    store.groups.items = [
      {
        group_id: 'episode',
        file_count: 2,
        total_size: 200,
        reclaimable_size: 100,
        representative_title: '小谢尔顿 (2017) – S03E19 – 第 19 集',
        poster_url: '/poster/episode',
      },
    ]
    store.groups.total = 1

    const wrapper = mount(GroupGrid)

    expect(wrapper.get('[data-test="episode-marker"]').text()).toBe('S03E19')
  })
})
