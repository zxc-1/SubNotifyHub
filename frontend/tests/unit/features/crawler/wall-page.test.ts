// tests/unit/features/crawler/wall-page.test.ts — 海报墙页面与详情弹层事件接线

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const toast = {
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
}

vi.mock('@/composables/useToast', () => ({
  useToast: () => toast,
}))

vi.mock('@/composables/useDebouncedSync', () => ({
  useDebouncedSync: (read: () => string, write: (value: string) => void) => ({
    model: read(),
    flush: () => write(read()),
  }),
}))

const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn(() => vi.fn())

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

const wsState = reactive({ connected: true, degraded: false })
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: wsState,
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))

const mockApi = {
  meta: vi.fn(),
  posters: {
    list: vi.fn(),
    refresh: vi.fn(),
    detail: vi.fn(),
    deliver: vi.fn(),
    refreshExternalMeta: vi.fn(),
  },
  tasks: {
    list: vi.fn(),
    upsert: vi.fn(),
    remove: vi.fn(),
    toggle: vi.fn(),
    run: vi.fn(),
  },
  dash: { get: vi.fn() },
  stats: { sectionStock: vi.fn() },
  settings: { load: vi.fn(), save: vi.fn() },
}

vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => mockApi,
}))

const RouterLinkStub = defineComponent({
  props: { to: { type: [String, Object], required: true } },
  template: '<a><slot /></a>',
})

const PosterDetailModalStub = defineComponent({
  emits: ['refresh', 'close', 'deliver'],
  template: `<button type="button" data-test="emit-external-refresh" @click="$emit('refresh', '1')">补全</button>`,
})

const WallPage = (await import('@/features/crawler/WallPage.vue')).default

describe('WallPage poster detail integration', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mockApi.posters.list.mockResolvedValue([])
    mockApi.posters.refresh.mockResolvedValue([])
    mockApi.posters.refreshExternalMeta.mockResolvedValue({
      externalMeta: { status: 'fresh', provider: 'javdb' },
    })
  })

  it('forwards PosterDetailModal refresh events to the external metadata refresh action', async () => {
    const wrapper = mount(WallPage, {
      global: {
        plugins: [createPinia()],
        stubs: {
          RouterLink: RouterLinkStub,
          Icon: true,
          CrawlerSettingsModal: true,
          PosterGrid: true,
          PosterDetailModal: PosterDetailModalStub,
        },
      },
    })
    await flushPromises()

    await wrapper.get('[data-test="emit-external-refresh"]').trigger('click')

    expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1')
  })
})
