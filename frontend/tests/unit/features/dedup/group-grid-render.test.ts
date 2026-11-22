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

  it('固定两列、每页 24 组：挂载后不再按列数调整页大小（首屏只请求一次）', async () => {
    // 旧版按 7 列海报网格把页大小对齐成 49，首屏会先请求 50 条再请求 49 条
    const store = useDedupStore()
    const setPageSize = vi.spyOn(store, 'setGroupsPageSize')

    mount(GroupGrid)
    await nextTick()

    expect(store.groups.page_size).toBe(24)
    expect(setPageSize).not.toHaveBeenCalled()
  })

  it('卡片上逐个列出版本：保留项在最前，带质量徽标与存储位置', () => {
    const store = useDedupStore()
    store.groups.items = [
      {
        group_id: 'g',
        file_count: 2,
        total_size: 300,
        reclaimable_size: 100,
        recommended_file_id: 'keep',
        representative_title: '流浪地球2 (2023) - 2160p',
        files: [
          { file_id: 'drop', path: '/volume1/a/流浪地球2 - 1080p.BluRay.x264.DTS.mkv', size: 100, data_source: 'emby' },
          { file_id: 'keep', path: '/影视库/流浪地球2.2023.2160p.WEB-DL.DV.HEVC.mkv', size: 200, data_source: '115', is_recommended: true },
        ],
      },
    ]
    store.groups.total = 1

    const rows = mount(GroupGrid).findAll('.gc-versions li')
    const row = (i: number) => ({
      mark: rows[i].get('.gc-mark').text(),
      badges: rows[i].findAll('.m-q').map((b) => b.text()),
      location: rows[i].get('.m-loc').text(),
    })

    expect(row(0)).toEqual({ mark: '保留', badges: ['4K', 'DV', 'HEVC', 'WEB-DL'], location: '115' })
    expect(row(1)).toEqual({ mark: '可清理', badges: ['1080p', 'AVC', 'BluRay'], location: '本地' })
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
