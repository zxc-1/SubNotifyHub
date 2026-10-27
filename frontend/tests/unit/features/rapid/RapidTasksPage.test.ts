import { beforeEach, describe, expect, it, vi } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import RapidTasksPage from '@/features/rapid/RapidTasksPage.vue'
import RapidTaskDetail from '@/features/rapid/components/RapidTaskDetail.vue'
import type { RapidTaskView } from '@/features/rapid/types'

const loadTasks = vi.hoisted(() => vi.fn())
const dispose = vi.hoisted(() => vi.fn())
const useTestStore = defineStore('rapid-test-page', {
  state: () => ({
    list: {
      items: [] as RapidTaskView[],
      loading: false,
      loaded: true,
      error: null,
      filter: 'all',
    },
    visibleItems: [] as RapidTaskView[],
    tabCounts: { all: 0, running: 0, waiting: 0, failed: 0, success: 0 },
    media: {},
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
    setFilter: vi.fn(),
    retryTask: vi.fn(),
    cancelTask: vi.fn(),
    deleteTask: vi.fn(),
    openTask: vi.fn(),
    closeDrawer: vi.fn(),
    confirmTask: vi.fn(),
    retryBatch: vi.fn(),
    cancelBatch: vi.fn(),
  },
})
vi.mock('@/features/rapid/store', () => ({ useRapidStore: () => useTestStore() }))
vi.mock('@/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn() }),
}))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn() }) }))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})
describe('Rapid native task wiring', () => {
  it('分享选择完成后刷新既有任务列表并继续保留监控组件', async () => {
    const wrapper = shallowMount(RapidTasksPage)
    const selection = wrapper.findComponent({ name: 'RapidShareSelection' })
    expect(selection.exists()).toBe(true)
    expect(loadTasks).toHaveBeenCalledTimes(1)
    selection.vm.$emit('submitted', [{ task_id: 'task-1' }])
    await wrapper.vm.$nextTick()
    expect(loadTasks).toHaveBeenCalledTimes(2)
    expect(wrapper.findComponent({ name: 'RapidTaskDetail' }).exists()).toBe(true)
    wrapper.unmount()
    expect(dispose).toHaveBeenCalledOnce()
  })

  it('任务详情明确显示 115 秒传或普通上传传输方式', async () => {
    const store = useTestStore()
    store.drawer.task = {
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
      transfer_mode: 'target_hash_rapid',
      material_mode: null,
      source_stage: 'native',
      progress_bytes: 1024,
      total_bytes: 1024,
      error_code: null,
      error_message: null,
      pending_reason: null,
      pending_name: null,
      created_at: '',
      updated_at: '',
    }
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
