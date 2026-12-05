import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { computed, reactive, ref, toRefs } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { JobView } from '@/types/media'
import { makeHealth, makeJob, makeRapidTask } from '../../../fixtures/media/jobs'

vi.mock('@/features/media/useMediaActivity', () => ({
  useMediaActivity: () => ({ rapid: ref(false), refresh: vi.fn().mockResolvedValue(undefined) }),
}))

const caps = reactive({ status: 'available', available: true, reason: null as string | null })
const capsLoad = vi.fn().mockResolvedValue(undefined)
const useFakeCaps = defineStore('caps-page-test', () => ({
  ...toRefs(caps),
  load: capsLoad,
  refresh: capsLoad,
  // 页头按它决定媒体组有没有「订阅」；任务中心的用例用不到
  feature: () => ({ available: false, reason: null, actions: [] }),
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const board = reactive({
  attention: [] as JobView[],
  attentionExternal: [] as ReturnType<typeof makeRapidTask>[],
  running: [] as JobView[],
  rapid: [] as ReturnType<typeof makeRapidTask>[],
  dedup: [] as never[],
})
const tasks = {
  start: vi.fn().mockResolvedValue(undefined),
  stop: vi.fn(),
  loadBoard: vi.fn().mockResolvedValue(null),
  cancel: vi.fn(),
  retry: vi.fn(),
  resume: vi.fn(),
  setPriority: vi.fn(),
  externalAction: vi.fn(),
  setQueue: vi.fn(),
  cleanupZombies: vi.fn(),
  retryDelivery: vi.fn(),
  intentFor: vi.fn(),
  resendIntent: vi.fn(),
  dismissIntent: vi.fn(),
  findJob: vi.fn(),
}
const tasksState = reactive({
  health: makeHealth(),
  healthError: null as unknown,
  loading: false,
  loaded: true,
  error: null as unknown,
  finishedTick: 0,
  queued: [] as JobView[],
  delayed: [] as JobView[],
  streamState: { status: 'open', degraded: false },
  engines: {
    rapid: { available: true, items: [], error: null },
    dedup: { available: true, items: [], error: null },
  },
  now: Date.parse('2026-12-04T12:00:00Z'),
  capacity: null as number | null,
})
const useFakeTasks = defineStore('tasks-page-test', () => ({
  ...toRefs(tasksState),
  lanes: computed(() => board),
  ...tasks,
}))
vi.mock('@/features/tasks/store', () => ({
  useTasksStore: () => useFakeTasks(),
  QUEUE_INTENT: 'queue:board',
}))

const net = { jobs: vi.fn(), job: vi.fn(), jobEvents: vi.fn() }
vi.mock('@/features/tasks/api', () => ({ useTasksApi: () => net }))

const prompt = vi.fn()
vi.mock('@/composables/usePrompt', () => ({ usePrompt: () => ({ prompt }) }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: TaskCenterPage } = await import('@/features/tasks/TaskCenterPage.vue')

let wrapper: VueWrapper | null = null
let router: ReturnType<typeof createRouter>
async function mountPage(url = '/admin/tasks') {
  const Stub = { template: '<div />' }
  router = createRouter({
    history: createMemoryHistory(),
    routes: ['/admin/tasks', '/admin/tasks/deliveries', '/admin/rapid', '/admin/dedup'].map(
      (path) => ({ path, component: Stub }),
    ),
  })
  await router.push(url)
  await router.isReady()
  wrapper = mount(TaskCenterPage, {
    attachTo: document.body,
    global: { plugins: [router], stubs: { teleport: true } },
  })
  await flushPromises()
  return wrapper
}

describe('任务中心页面', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    Object.assign(caps, { status: 'available', available: true, reason: null })
    board.attention = []
    board.attentionExternal = []
    board.running = []
    board.rapid = []
    tasksState.streamState.degraded = false
    tasksState.health = makeHealth()
    net.jobs.mockResolvedValue({ items: [], next_cursor: null, total: null })
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('原生后端不可用时整页说明原因，不启动调度台', async () => {
    Object.assign(caps, { status: 'unavailable', available: false, reason: 'NOT_DEPLOYED' })
    const w = await mountPage()
    expect(w.text()).toContain('任务中心暂时不可用')
    expect(w.text()).toContain('没有原生媒体接口')
    expect(tasks.start).not.toHaveBeenCalled()
  })

  it('可用时启动调度台，按区显示；离开页面时停掉', async () => {
    board.attention = [makeJob({ job_id: 'f', state: 'failed', actions: { retry: true } })]
    board.running = [makeJob({ job_id: 'r' })]
    board.rapid = [makeRapidTask()]
    const w = await mountPage()
    expect(tasks.start).toHaveBeenCalledTimes(1)
    expect(w.find('[data-section="attention"] [data-job="f"]').exists()).toBe(true)
    expect(w.find('[data-section="running"] [data-job="r"]').exists()).toBe(true)
    expect(w.find('[data-section="running"] [data-engine="rapid"]').exists()).toBe(true)
    expect(w.find('[data-section="history"]').exists()).toBe(true)
    w.unmount()
    wrapper = null
    expect(tasks.stop).toHaveBeenCalledTimes(1)
  })

  it('事件流降级时在页头提示', async () => {
    tasksState.streamState.degraded = true
    const w = await mountPage()
    expect(w.find('[data-test="stream-degraded"]').exists()).toBe(true)
  })

  it('调度条的执行中拿任务设置里的同时执行数当上限', async () => {
    tasksState.health = makeHealth({ job_counts: { running: 1 }, worker: { active: 2, capacity: 1, last_tick_at: null } })
    tasksState.capacity = 1
    try {
      const w = await mountPage()
      expect(w.find('[data-fact="running"] dd').text()).toBe('1 / 1')
    } finally {
      tasksState.capacity = null
    }
  })

  it('暂停领取时排队区写明要恢复领取后才会开始', async () => {
    tasksState.health = makeHealth({ queue_paused: true })
    tasksState.queued = [makeJob({ job_id: 'q', state: 'queued' })]
    try {
      const w = await mountPage()
      const queue = w.find('[data-section="queue"]')
      expect(queue.find('[data-test="queue-paused"]').exists()).toBe(true)
      expect(queue.findAll('[data-queue-row]')).toHaveLength(1)
    } finally {
      tasksState.queued = []
    }
  })

  it('需要处理的「重试」直接提交；提示说重新排队，带「查看任务」打开详情', async () => {
    const job = makeJob({ job_id: 'f', state: 'failed', actions: { retry: true } })
    board.attention = [job]
    // 后端的重试回执 created 恒为 false（改的是原任务，不是新建）
    tasks.retry.mockResolvedValue({
      job_id: 'f',
      state: 'queued',
      revision: 2,
      attempt_no: 2,
      created: false,
    })
    net.job.mockResolvedValue(job)
    net.jobEvents.mockResolvedValue({ items: [], next_cursor: null, total: null })
    const w = await mountPage()
    await w.find('[data-job="f"] [data-action="retry"]').trigger('click')
    await flushPromises()
    expect(tasks.retry).toHaveBeenCalledWith(job)
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('重试任务：已重新排队')
    opts.action.onClick()
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBe('f')
    expect(net.job).toHaveBeenCalledWith('f', expect.anything())
  })

  it('地址带 ?job= 时直接打开那个任务的详情；关掉详情时去掉这个参数', async () => {
    const job = makeJob({ job_id: 'j1' })
    net.job.mockResolvedValue(job)
    net.jobEvents.mockResolvedValue({ items: [], next_cursor: null, total: null })
    const w = await mountPage('/admin/tasks?job=j1')
    expect(net.job).toHaveBeenCalledWith('j1', expect.anything())
    expect(w.find('.drawer').exists()).toBe(true)
    await w.find('.drawer [aria-label="关闭"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.job).toBeUndefined()
    expect(w.find('.drawer').exists()).toBe(false)
  })

  it('取消任务要先确认，不确认就不提交；秒传的取消也一样', async () => {
    const job = makeJob({ job_id: 'r', actions: { cancel: true } })
    const rapid = makeRapidTask()
    board.running = [job]
    board.rapid = [rapid]
    const w = await mountPage()

    confirm.mockResolvedValueOnce(false)
    await w.find('[data-job="r"] [data-action="cancel"]').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenLastCalledWith(expect.objectContaining({ okText: '取消任务' }))
    expect(tasks.cancel).not.toHaveBeenCalled()

    confirm.mockResolvedValueOnce(true)
    tasks.cancel.mockResolvedValue({ job_id: 'r', state: 'cancel_requested', revision: 2 })
    await w.find('[data-job="r"] [data-action="cancel"]').trigger('click')
    await flushPromises()
    expect(tasks.cancel).toHaveBeenCalledWith(job)

    confirm.mockResolvedValueOnce(false)
    await w.find('[data-engine="rapid"] [data-action="cancel"]').trigger('click')
    await flushPromises()
    expect(tasks.externalAction).not.toHaveBeenCalled()
  })

  it('需要处理里列出失败的秒传任务，点「重试」走任务中心的跨引擎重试', async () => {
    const failed = makeRapidTask({
      task_id: 'r-fail',
      native_state: 'failed',
      actions: { cancel: false, retry: true },
    })
    board.attentionExternal = [failed]
    tasks.externalAction.mockResolvedValue({ task_id: 'r-fail' })
    const w = await mountPage()
    const card = w.find('[data-section="attention"] [data-task="r-fail"]')
    expect(card.exists()).toBe(true)
    expect(w.find('[data-section="attention"] .m-count').text()).toBe('1')
    await card.find('[data-action="retry"]').trigger('click')
    await flushPromises()
    expect(tasks.externalAction).toHaveBeenCalledWith('rapid', failed, 'retry')
    expect(toast.success).toHaveBeenCalled()
  })

  it('「确认后继续」要填原因，取消输入不提交', async () => {
    const job = makeJob({ job_id: 'w', state: 'waiting_review', actions: { resume: true } })
    board.attention = [job]
    const w = await mountPage()
    prompt.mockResolvedValueOnce(null)
    await w.find('[data-job="w"] [data-action="resume"]').trigger('click')
    await flushPromises()
    expect(tasks.resume).not.toHaveBeenCalled()
    prompt.mockResolvedValueOnce('核对过了')
    tasks.resume.mockResolvedValue({ job_id: 'w', state: 'queued', revision: 2 })
    await w.find('[data-job="w"] [data-action="resume"]').trigger('click')
    await flushPromises()
    expect(tasks.resume).toHaveBeenCalledWith(job, '核对过了')
  })

  it('点卡片打开详情抽屉', async () => {
    const job = makeJob({ job_id: 'r' })
    board.running = [job]
    net.job.mockResolvedValue(job)
    net.jobEvents.mockResolvedValue({ items: [], next_cursor: null, total: null })
    const w = await mountPage()
    await w.find('[data-job="r"] .tc-job-main').trigger('click')
    await flushPromises()
    expect(net.job).toHaveBeenCalledWith('r', expect.anything())
    expect(w.find('[role="dialog"]').exists()).toBe(true)
  })

  it('暂停领取走调度条；清理僵尸任务要先确认，结果写回收了几个', async () => {
    tasks.setQueue.mockResolvedValue({ queue_paused: true, scheduler_paused: false, revision: 8 })
    const w = await mountPage()
    await w.find('[data-control="queue"]').trigger('click')
    await flushPromises()
    expect(tasks.setQueue).toHaveBeenCalledWith({ paused: true })

    confirm.mockResolvedValueOnce(false)
    await w.find('[data-action="cleanup"]').trigger('click')
    await flushPromises()
    expect(tasks.cleanupZombies).not.toHaveBeenCalled()

    confirm.mockResolvedValueOnce(true)
    tasks.cleanupZombies.mockResolvedValue({ cleaned_count: 3, items: [], has_more: false })
    await w.find('[data-action="cleanup"]').trigger('click')
    await flushPromises()
    expect(tasks.cleanupZombies).toHaveBeenCalledWith(30)
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('3'))
  })
})
