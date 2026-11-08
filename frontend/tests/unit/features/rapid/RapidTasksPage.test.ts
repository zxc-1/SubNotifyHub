import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub, shallowMount } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import RapidTasksPage from '@/features/rapid/RapidTasksPage.vue'
import RapidTaskDetail from '@/features/rapid/components/RapidTaskDetail.vue'
import type { RapidTaskView } from '@/features/rapid/types'

const loadTasks = vi.hoisted(() => vi.fn())
const dispose = vi.hoisted(() => vi.fn())
// pinia 会把 actions 包一层，断言要对原始 mock
const acts = vi.hoisted(() => ({
  setFilter: vi.fn(),
  setQuery: vi.fn(),
  loadMore: vi.fn(),
  retryTask: vi.fn(),
  cancelTask: vi.fn(),
  deleteTask: vi.fn(),
  openTask: vi.fn(),
  confirmTask: vi.fn(),
}))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
const confirmMock = vi.hoisted(() => vi.fn())

type Section = { key: 'active' | 'attention' | 'done'; items: RapidTaskView[]; total: number; hasMore: boolean; loadingMore: boolean }

const useTestStore = defineStore('rapid-test-page', {
  state: () => ({
    list: {
      items: [] as RapidTaskView[],
      loading: false,
      loaded: true,
      error: null as string | null,
      filter: 'all',
      query: '',
    },
    sections: [] as Section[],
    visibleItems: [] as RapidTaskView[],
    tabCounts: { all: 0, running: 0, waiting: 0, failed: 0, success: 0 },
    media: {},
    batchViews: {},
    drawer: {
      open: true,
      task: null as RapidTaskView | null,
      batch: null,
      attempts: [],
      loading: false,
      error: null,
    },
  }),
  actions: {
    loadTasks,
    dispose,
    ...acts,
    closeDrawer: vi.fn(),
    retryBatch: vi.fn(),
    cancelBatch: vi.fn(),
  },
})
vi.mock('@/features/rapid/store', () => ({ useRapidStore: () => useTestStore() }))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: confirmMock }) }))

function makeTask(overrides: Partial<RapidTaskView> = {}): RapidTaskView {
  return {
    task_id: 'task-1',
    batch_id: null,
    parent_task_id: null,
    source_type: 'share_url',
    provider: 'quark_share',
    source_identity: 'share',
    source_path: 'Movie.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'success',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 0,
    error_code: null,
    error_message: null,
    pending_reason: null,
    pending_name: null,
    created_at: '',
    updated_at: '',
    ...overrides,
  }
}
const section = (key: Section['key'], items: RapidTaskView[], total: number, hasMore = false): Section => ({ key, items, total, hasMore, loadingMore: false })

const MediaShellStub = { template: '<div class="media-shell-stub"><slot name="actions" /><slot name="stats" /></div>' }
function mountPage() {
  return mount(RapidTasksPage, {
    global: {
      stubs: {
        MediaShell: MediaShellStub,
        RouterLink: RouterLinkStub,
        RapidTaskDetail: true,
        RapidNewTransferDrawer: true,
        RapidRunRow: true,
        RapidBatchRow: true,
        RapidAttentionCard: true,
        RapidDoneItem: true,
      },
    },
  })
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})
describe('秒传任务页', () => {
  it('页头：齿轮直达配置页的秒传面板，「新建转存」打开抽屉；抽屉提交后刷新任务列表；详情抽屉常驻；离开页面时释放', async () => {
    const w = mountPage()
    expect(loadTasks).toHaveBeenCalledTimes(1)
    const gear = w.findAllComponents(RouterLinkStub).find((l) => l.props('to') === '/admin/config?service=rapid')
    expect(gear?.attributes('aria-label')).toBe('秒传来源配置')

    const drawer = w.findComponent({ name: 'RapidNewTransferDrawer' })
    expect(drawer.props('open')).toBe(false)
    await w.get('[data-test="new-transfer"]').trigger('click')
    expect(drawer.props('open')).toBe(true)
    drawer.vm.$emit('submitted', [{ task_id: 'task-1' }])
    await w.vm.$nextTick()
    expect(loadTasks).toHaveBeenCalledTimes(2)
    drawer.vm.$emit('close')
    await w.vm.$nextTick()
    expect(drawer.props('open')).toBe(false)

    expect(w.findComponent({ name: 'RapidTaskDetail' }).exists()).toBe(true)
    w.unmount()
    expect(dispose).toHaveBeenCalledOnce()
  })

  it('状态筛选：全部 / 进行中 / 待确认 / 失败 / 已入库，计数取全量；当前项按下；有待确认、失败时计数上色', async () => {
    const store = useTestStore()
    store.tabCounts = { all: 17, running: 6, waiting: 1, failed: 3, success: 5 }
    store.list.filter = 'failed'
    const w = mountPage()
    const buttons = w.get('[role="group"][aria-label="按状态筛选"]').findAll('button')

    expect(buttons.map((b) => b.text())).toEqual(['全部17', '进行中6', '待确认1', '失败3', '已入库5'])
    expect(buttons.map((b) => b.attributes('aria-pressed'))).toEqual(['false', 'false', 'false', 'true', 'false'])
    expect(buttons[2].classes()).toContain('tone-warn')
    expect(buttons[3].classes()).toContain('tone-err')
    await buttons[1].trigger('click')
    expect(acts.setFilter).toHaveBeenCalledWith('running')

    store.tabCounts = { all: 5, running: 0, waiting: 0, failed: 0, success: 5 }
    await w.vm.$nextTick()
    expect(buttons[2].classes()).not.toContain('tone-warn')
    expect(buttons[3].classes()).not.toContain('tone-err')
  })

  it('「全部」分三区：进行中同一批量聚合成一行，需要处理、最近完成；标题写各区全量计数；有下一页的区可以加载更多', async () => {
    const store = useTestStore()
    const t1 = makeTask({ task_id: 't1', batch_id: 'b1', status: 'uploading' })
    const t2 = makeTask({ task_id: 't2', status: 'rapiding' })
    const t3 = makeTask({ task_id: 't3', batch_id: 'b1', status: 'pending' })
    const f1 = makeTask({ task_id: 'f1', status: 'failed' })
    const d1 = makeTask({ task_id: 'd1', status: 'success' })
    store.sections = [section('active', [t1, t2, t3], 3), section('attention', [f1], 21, true), section('done', [d1], 1)]
    const w = mountPage()

    expect(w.findAll('.m-section-title').map((h) => h.text())).toEqual(['进行中3', '需要处理21', '最近完成1'])
    const batch = w.findComponent({ name: 'RapidBatchRow' })
    expect(batch.props('batchId')).toBe('b1')
    expect((batch.props('tasks') as RapidTaskView[]).map((t) => t.task_id)).toEqual(['t1', 't3'])
    expect(w.findAllComponents({ name: 'RapidRunRow' }).map((r) => (r.props('task') as RapidTaskView).task_id)).toEqual(['t2'])
    expect(w.findComponent({ name: 'RapidAttentionCard' }).props('task')).toEqual(f1)
    expect(w.findComponent({ name: 'RapidDoneItem' }).props('task')).toEqual(d1)

    const more = w.findAll('[data-test="load-more"]')
    expect(more).toHaveLength(1)
    expect(w.get('[data-section="attention"]').text()).toContain('已显示 1 / 21')
    await more[0].trigger('click')
    expect(acts.loadMore).toHaveBeenCalledWith('attention')
  })

  it('「全部」里空的区不显示；三区都空时给出空状态和「新建转存」', async () => {
    const store = useTestStore()
    store.sections = [section('active', [], 0), section('attention', [], 0), section('done', [makeTask({ task_id: 'd1' })], 1)]
    const w = mountPage()
    expect(w.findAll('[data-section]').map((s) => s.attributes('data-section'))).toEqual(['done'])
    expect(w.find('.rapid-empty').exists()).toBe(false)

    store.sections = [section('active', [], 0), section('attention', [], 0), section('done', [], 0)]
    await w.vm.$nextTick()
    expect(w.findAll('[data-section]')).toHaveLength(0)
    const empty = w.get('.rapid-empty')
    expect(empty.text()).toContain('还没有转存任务')
    await empty.get('button').trigger('click')
    expect(w.findComponent({ name: 'RapidNewTransferDrawer' }).props('open')).toBe(true)
  })

  it('按名字搜索：输入停顿后才搜、回车立刻搜；有关键词时可一键清空', async () => {
    vi.useFakeTimers()
    try {
      const store = useTestStore()
      const w = mountPage()
      const input = w.get('[data-test="rapid-search"]')
      expect(input.attributes('placeholder')).toContain('文件名')
      await input.setValue('Du')
      await input.setValue('Dune')
      expect(acts.setQuery).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(400)
      expect(acts.setQuery).toHaveBeenCalledTimes(1)
      expect(acts.setQuery).toHaveBeenLastCalledWith('Dune')

      await input.setValue('庆余年')
      await input.trigger('keydown', { key: 'Enter' })
      expect(acts.setQuery).toHaveBeenLastCalledWith('庆余年')
      await vi.advanceTimersByTimeAsync(400)
      expect(acts.setQuery).toHaveBeenCalledTimes(2)

      store.list.query = '庆余年'
      await w.vm.$nextTick()
      await w.get('[data-test="rapid-search-clear"]').trigger('click')
      expect(acts.setQuery).toHaveBeenLastCalledWith('')
      expect((input.element as HTMLInputElement).value).toBe('')
    } finally {
      vi.useRealTimers()
    }
  })

  it('搜索没有命中时说明是哪个关键词，并可清空搜索；不显示「还没有转存任务」', async () => {
    const store = useTestStore()
    store.list.query = '沙丘'
    store.sections = [section('active', [], 0), section('attention', [], 0), section('done', [], 0)]
    const w = mountPage()
    const empty = w.get('.rapid-empty')
    expect(empty.text()).toContain('没有名字含「沙丘」的任务')
    expect(empty.text()).not.toContain('还没有转存任务')
    await empty.get('button').trigger('click')
    expect(acts.setQuery).toHaveBeenLastCalledWith('')

    store.list.filter = 'failed'
    store.sections = [section('attention', [], 0)]
    await w.vm.$nextTick()
    expect(w.get('[data-section="attention"]').text()).toContain('没有名字含「沙丘」的失败任务')
  })

  it('只看一种状态时只显示对应的区，标题跟着筛选走；没有任务时写明是哪一类没有', () => {
    const store = useTestStore()
    store.list.filter = 'failed'
    store.sections = [section('attention', [], 0)]
    const w = mountPage()
    expect(w.get('.m-section-title').text()).toBe('失败0')
    expect(w.get('[data-section="attention"]').text()).toContain('没有失败的任务')
    expect(w.find('.rapid-empty').exists()).toBe(false)
  })

  it('卡片上的操作接到 store：重试、取消直接发；继续入库、删除失败记录先确认', async () => {
    const store = useTestStore()
    const f1 = makeTask({ task_id: 'f1', status: 'failed' })
    const r1 = makeTask({ task_id: 'r1', status: 'rapiding' })
    store.sections = [section('active', [r1], 1), section('attention', [f1], 1), section('done', [], 0)]
    const w = mountPage()
    const card = w.findComponent({ name: 'RapidAttentionCard' })

    card.vm.$emit('retry', 'f1')
    await flushPromises()
    expect(acts.retryTask).toHaveBeenCalledWith('f1')
    expect(toast.success).toHaveBeenCalledWith('已重新发起任务')

    confirmMock.mockResolvedValueOnce(false)
    card.vm.$emit('confirm', 'f1')
    await flushPromises()
    expect(confirmMock).toHaveBeenLastCalledWith(expect.objectContaining({ title: '继续入库？' }))
    expect(acts.confirmTask).not.toHaveBeenCalled()
    confirmMock.mockResolvedValueOnce(true)
    card.vm.$emit('confirm', 'f1')
    await flushPromises()
    expect(acts.confirmTask).toHaveBeenCalledWith('f1')

    confirmMock.mockResolvedValueOnce(true)
    card.vm.$emit('delete', 'f1')
    await flushPromises()
    expect(confirmMock).toHaveBeenLastCalledWith(expect.objectContaining({ title: '删除失败记录？', danger: true }))
    expect(acts.deleteTask).toHaveBeenCalledWith('f1')

    const row = w.findComponent({ name: 'RapidRunRow' })
    row.vm.$emit('cancel', 'r1')
    await flushPromises()
    expect(acts.cancelTask).toHaveBeenCalledWith('r1')
    expect(toast.success).toHaveBeenCalledWith('已请求取消')
    row.vm.$emit('open', r1)
    expect(acts.openTask).toHaveBeenCalledWith(r1)
  })

  it('任务详情明确显示 115 秒传或普通上传传输方式', async () => {
    const store = useTestStore()
    store.drawer.task = makeTask({ status: 'success', transfer_mode: 'target_hash_rapid', source_stage: 'native', progress_bytes: 1024, total_bytes: 1024 })
    const wrapper = shallowMount(RapidTaskDetail, {
      global: { stubs: { Drawer: { template: '<div><slot /><slot name="footer" /></div>' } } },
    })
    expect(wrapper.text()).toContain('传输方式')
    expect(wrapper.text()).toContain('115 秒传')
    store.drawer.task.transfer_mode = 'target_native_upload'
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('普通上传')
  })
})
