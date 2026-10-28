// 组详情抽屉的两步流程：版本对比里选保留 / 勾清理 → 预览逐文件列出计划 → 执行。
// 只 mock API 边界（网络）与 toast，store 用真实实现。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const api = {
  scan: { active: vi.fn(), status: vi.fn(), start: vi.fn(), cancel: vi.fn(), pause: vi.fn(), resume: vi.fn() },
  groups: { list: vi.fn(), detail: vi.fn(), media: vi.fn().mockResolvedValue({}) },
  history: { list: vi.fn().mockResolvedValue([]) },
  files: { detail: vi.fn(), recommend: vi.fn(), clean: vi.fn(), thumbnailUrl: vi.fn() },
  clean: { preview: vi.fn(), execute: vi.fn(), batch: vi.fn() },
  monitor: { config: vi.fn(), saveConfig: vi.fn(), logs: vi.fn() },
  templates: { list: vi.fn(), active: vi.fn(), setActive: vi.fn(), save: vi.fn(), remove: vi.fn() },
}
const toast = { success: vi.fn(), error: vi.fn(), warn: vi.fn(), info: vi.fn() }

vi.mock('@/features/dedup/api', () => ({ useDedupApi: () => api }))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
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
const GroupDrawer = (await import('@/features/dedup/components/GroupDrawer.vue')).default

const detailWithKeep = (keep: string) => ({
  group_id: 'g1',
  media_title: '沙丘2 (2024)',
  representative_title: '沙丘2 (2024)',
  match_type: 'media_id',
  file_count: 2,
  total_size: 300,
  reclaimable_size: keep === 'big' ? 100 : 200,
  recommended_file_id: keep,
  files: [
    { file_id: 'big', path: '/115/Dune.Part.Two.2024.2160p.WEB-DL.DV.HEVC.mkv', title: 'Dune.Part.Two.2024.2160p', size: 200, data_source: '115', quality_score: 88, is_recommended: keep === 'big' },
    { file_id: 'small', path: '/nas/Dune.Part.Two.2024.1080p.BluRay.x264.mkv', title: 'Dune.Part.Two.2024.1080p', size: 100, data_source: 'emby', quality_score: 61, is_recommended: keep === 'small' },
  ],
})

async function mountOpened() {
  api.groups.detail.mockResolvedValue(detailWithKeep('big'))
  api.groups.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 24, task_id: 'scan-1' })
  const store = useDedupStore()
  await store.loadGroups()
  await store.openGroup('g1')
  const wrapper = mount(GroupDrawer, { global: { stubs: { teleport: true } } })
  await flushPromises()
  return { store, wrapper }
}

const column = (wrapper: Awaited<ReturnType<typeof mountOpened>>['wrapper'], id: string) => wrapper.get(`.vc-head[data-file-id="${id}"]`)

describe('GroupDrawer 两步清理', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('详情：保留列只显示「不清理」，其他版本默认勾选清理，底部汇总待清理的数量与体积', async () => {
    const { wrapper } = await mountOpened()

    expect(column(wrapper, 'big').get('.vc-keep').attributes('aria-pressed')).toBe('true')
    expect(column(wrapper, 'big').find('.file-check').exists()).toBe(false)
    expect(column(wrapper, 'big').text()).toContain('不清理')
    expect(column(wrapper, 'small').get('.vc-keep').attributes('aria-pressed')).toBe('false')
    expect((column(wrapper, 'small').get('.file-check').element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.get('.gd-sum').text()).toMatch(/清理\s*1\s*个文件，释放\s*100 B/)
    expect(wrapper.get('.dedup-file-row[data-file-id="small"] .file-path').attributes('title')).toBe('/nas/Dune.Part.Two.2024.1080p.BluRay.x264.mkv')
  })

  it('改保留版本：按同一快照调推荐接口并静默刷新，新保留项不再勾选、旧保留项改为清理', async () => {
    const { wrapper } = await mountOpened()
    api.files.recommend.mockResolvedValue({ file_id: 'small', group_id: 'g1' })
    api.groups.detail.mockResolvedValue(detailWithKeep('small'))

    await column(wrapper, 'small').get('.vc-keep').trigger('click')
    await flushPromises()

    expect(api.files.recommend).toHaveBeenCalledWith('small', 'scan-1')
    expect(column(wrapper, 'small').get('.vc-keep').attributes('aria-pressed')).toBe('true')
    expect((column(wrapper, 'big').get('.file-check').element as HTMLInputElement).checked).toBe(true)
    expect(toast.success).toHaveBeenCalledWith('已改为保留这个版本')
  })

  it('取消所有清理勾选后不能预览', async () => {
    const { wrapper } = await mountOpened()

    await column(wrapper, 'small').get('.file-check').trigger('change')

    expect(wrapper.get('.gd-sum').text()).toBe('没有勾选要清理的版本')
    expect(wrapper.get('.gd-foot .m-btn-primary').attributes('disabled')).toBeDefined()
  })

  it('预览：逐文件列出计划，不可执行的标出原因并跳过；确认按钮只算可执行的文件', async () => {
    const { wrapper } = await mountOpened()
    api.clean.preview.mockResolvedValue({
      plan_id: 'plan-1',
      items: [{ file_id: 'small', allowed: false, status: 'blocked', remote_action: 'none', local_action: 'none', warnings: [], size_bytes: 100 }],
    })

    await wrapper.get('.gd-foot .m-btn-primary').trigger('click')
    await flushPromises()

    expect(api.clean.preview).toHaveBeenCalledWith({ file_ids: ['small'], action: 'trash', local_action: 'quarantine', task_id: 'scan-1' })
    expect(api.clean.execute).not.toHaveBeenCalled()
    const rows = wrapper.findAll('.pv-row')
    expect(rows.map((r) => [r.attributes('data-file-id'), r.classes().find((c) => c.startsWith('is-'))])).toEqual([
      ['big', 'is-keep'],
      ['small', 'is-block'],
    ])
    expect(rows[1].text()).toContain('不支持自动清理')
    expect(wrapper.get('.pv-warn').text()).toContain('有 1 个文件无法自动清理，会被跳过')
    const confirm = wrapper.get('.gd-foot .m-btn-danger')
    expect(confirm.text()).toBe('清理 0 个文件')
    expect(confirm.attributes('disabled')).toBeDefined()
  })

  it('执行后组被删除（只剩一个版本）：提示清理结果与「这组已没有重复」', async () => {
    const { store, wrapper } = await mountOpened()
    api.clean.preview.mockResolvedValue({
      plan_id: 'plan-1',
      items: [{ file_id: 'small', allowed: true, status: 'planned', remote_action: 'trash', local_action: 'none', warnings: [], size_bytes: 100 }],
    })
    api.clean.execute.mockResolvedValue({ plan_id: 'plan-1', status: 'completed', success_count: 1, failed_count: 0 })
    await wrapper.get('.gd-foot .m-btn-primary').trigger('click')
    await flushPromises()
    const { ApiError } = await import('@/api/errors')
    api.groups.detail.mockRejectedValue(new ApiError('重复组 g1 不存在', 404, 'dedup.groups.not_found'))

    await wrapper.get('.gd-foot .m-btn-danger').trigger('click')
    await flushPromises()

    expect(api.clean.execute).toHaveBeenCalledWith({ plan_id: 'plan-1' })
    expect(toast.success).toHaveBeenCalledWith('已清理 1 个文件，这组已没有重复')
    expect(store.drawer.open).toBe(false)
  })
})
