import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const active = vi.fn().mockResolvedValue({ active: false, job: null })
const mockOnRefresh = vi.fn(() => vi.fn())

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({ markSynced: vi.fn(), onRefresh: mockOnRefresh }),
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

const ImportDock = (await import('@/features/crawler/components/ImportDock.vue')).default
const { useCrawlerStore } = await import('@/features/crawler/store')

function mountDock() {
  return mount(ImportDock, { global: { stubs: { teleport: true } } })
}

describe('ImportDock', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    active.mockResolvedValue({ active: false, job: null })
  })

  it('rehydrates the active import when the global dock mounts', async () => {
    mountDock()
    await flushPromises()

    expect(active).toHaveBeenCalledTimes(1)
  })

  // 导入弹窗本身就在显示同一份进度 / 结果，浮岛再叠在遮罩后面是重复信息；弹窗关掉后浮岛接着显示。
  it('导入弹窗打开时不显示浮岛，关掉弹窗后浮岛接着显示', async () => {
    const store = useCrawlerStore()
    store.importState.status = 'polling'
    store.importState.job = { job_id: 'j1', import_id: 'i1', status: 'running', phase: 'committing', progress_rows: 1, total_rows: 2 } as never
    store.importModalOpen = true
    const wrapper = mountDock()
    await flushPromises()

    expect(store.importActive).toBe(true)
    expect(wrapper.find('[data-test="import-dock"]').exists()).toBe(false)

    store.importModalOpen = false
    await flushPromises()
    expect(wrapper.find('[data-test="import-dock"]').exists()).toBe(true)
  })

  it('committing 阶段展示已用时（跑动时可观测），不再只有一根光条', async () => {
    const store = useCrawlerStore()
    store.importState.status = 'polling'
    store.importState.job = {
      job_id: 'j1',
      import_id: 'i1',
      status: 'running',
      phase: 'committing',
      progress_rows: 0,
      total_rows: null,
      started_at: null,
      finished_at: null,
      result: null,
      error: null,
    } as never
    store.importState.startedAt = Date.now() - 12_000
    const wrapper = mountDock()
    await flushPromises()

    // dock 展示已用时（12 秒 → 含「12」的耗时文案），committing 无逐行进度时也让用户看到「在跑」。
    expect(wrapper.get('[data-test="import-dock-elapsed"]').text()).toMatch(/\d/)
  })

  it('进行中的行数带千分位，与导入弹窗一致', async () => {
    const store = useCrawlerStore()
    store.importState.status = 'polling'
    store.importState.job = {
      job_id: 'j1',
      import_id: 'i1',
      status: 'running',
      phase: 'reading',
      progress_rows: 1234,
      total_rows: 423570,
      started_at: null,
      finished_at: null,
      result: null,
      error: null,
    } as never
    const wrapper = mountDock()
    await flushPromises()

    expect(wrapper.get('[data-test="import-dock"]').text()).toContain('1,234 / 423,570 行')
  })

  it('apply done 终态常驻展示结果统计 + 完成图标，不瞬时消失', async () => {
    const store = useCrawlerStore()
    store.importState.status = 'done'
    store.importState.applyResult = {
      applied: true,
      import_id: 'i1',
      source_rows: 6,
      insert_rows: 3,
      update_rows: 1,
      skip_rows: 2,
      stale_rows: 0,
      conflict_rows: 0,
      invalid_rows: 0,
      duplicate_identity_rows: 0,
      backup_id: 'b1',
      backup_name: 'backup.db',
      sources: {},
      warnings: [],
    } as never
    store.importState.startedAt = Date.now() - 40_000
    store.importState.endedAt = Date.now()
    const wrapper = mountDock()
    await flushPromises()

    expect(wrapper.find('[data-test="import-dock"]').exists()).toBe(true)
    const text = wrapper.get('[data-test="import-dock"]').text()
    expect(text).toContain('3') // 新增
    expect(text).toContain('1') // 更新
    expect(text).toContain('2') // 跳过
  })

  it('终态提供关闭按钮，点击后 dock 收起（dismissImportDock）', async () => {
    const store = useCrawlerStore()
    store.importState.status = 'done'
    store.importState.applyResult = {
      applied: true,
      import_id: 'i1',
      source_rows: 1,
      insert_rows: 1,
      update_rows: 0,
      skip_rows: 0,
      stale_rows: 0,
      conflict_rows: 0,
      invalid_rows: 0,
      duplicate_identity_rows: 0,
      backup_id: 'b1',
      backup_name: 'backup.db',
      sources: {},
      warnings: [],
    } as never
    store.importState.endedAt = Date.now()
    const wrapper = mountDock()
    await flushPromises()

    const dismiss = wrapper.get('[data-test="import-dock-dismiss"]')
    await dismiss.trigger('click')

    expect(store.importActive).toBe(false)
    expect(wrapper.find('[data-test="import-dock"]').exists()).toBe(false)
  })

  it('运行中（polling）不渲染关闭按钮，避免误收起进行中的导入', async () => {
    const store = useCrawlerStore()
    store.importState.status = 'polling'
    store.importState.job = {
      job_id: 'j1',
      import_id: 'i1',
      status: 'running',
      phase: 'reading',
      progress_rows: 10,
      total_rows: 100,
      started_at: null,
      finished_at: null,
      result: null,
      error: null,
    } as never
    store.importState.startedAt = Date.now()
    const wrapper = mountDock()
    await flushPromises()

    expect(wrapper.find('[data-test="import-dock-dismiss"]').exists()).toBe(false)
  })
})
