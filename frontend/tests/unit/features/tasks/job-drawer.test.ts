import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import type { EventView, JobView } from '@/types/media'
import { _resetCooldownsForTest, startCooldown } from '@/api/media/cooldown'
import { writeKey } from '@/features/tasks/writeKeys'
import { makeDeliverySummary, makeJob } from '../../../fixtures/media/jobs'

const net = { job: vi.fn(), jobEvents: vi.fn() }
vi.mock('@/features/tasks/api', () => ({ useTasksApi: () => net }))

const actions = {
  cancel: vi.fn(),
  retry: vi.fn(),
  resume: vi.fn(),
  setPriority: vi.fn(),
  retryDelivery: vi.fn(),
  resendIntent: vi.fn(),
  dismissIntent: vi.fn(),
  findJob: vi.fn(),
  intentFor: vi.fn(),
}
const useFakeTasks = defineStore('tasks-drawer-test', () => ({ ...actions }))
vi.mock('@/features/tasks/store', () => ({ useTasksStore: () => useFakeTasks() }))

const prompt = vi.fn()
vi.mock('@/composables/usePrompt', () => ({ usePrompt: () => ({ prompt }) }))
const confirm = vi.fn()
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: JobDrawer } = await import('@/features/tasks/components/JobDrawer.vue')

const NOW = Date.parse('2026-12-04T12:00:00Z')

function event(overrides: Partial<EventView> = {}): EventView {
  return {
    event_id: 1,
    event_type: 'log.recorded',
    level: 'INFO',
    job_id: 'j',
    subscription_id: null,
    attempt_no: 1,
    step_key: null,
    code: null,
    created_at: '2026-12-04T11:00:00Z',
    payload: { message: '开始扫描' },
    actor_key: 'admin:admin',
    origin: 'admin_api',
    owner_key: 'library:default',
    request_id: 'r',
    trace_id: 'trace_1',
    backend_instance_id: 'b',
    operation_key: null,
    ...overrides,
  }
}

function detail(overrides: Partial<JobView> = {}): JobView {
  return makeJob({
    job_id: 'j',
    // 步骤状态是后端 stores/jobs.py 的 _STEPS：完成是 confirmed
    steps: [
      { key: 'scan', state: 'confirmed', processed: 3, total: 3, error: null },
      { key: 'transfer', state: 'running', processed: 1, total: 4, error: null },
    ],
    actions: { cancel: true, retry: false, resume: false, reprioritize: false },
    ...overrides,
  })
}

let wrapper: VueWrapper | null = null
async function open(job: JobView) {
  net.job.mockResolvedValue(job)
  wrapper = mount(JobDrawer, {
    props: { jobId: job.job_id, now: NOW },
    attachTo: document.body,
    global: { stubs: { teleport: true } },
  })
  await flushPromises()
  return wrapper
}

describe('任务详情抽屉', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    actions.intentFor.mockReturnValue(undefined)
    actions.findJob.mockReturnValue(undefined)
    confirm.mockResolvedValue(true)
    net.jobEvents.mockResolvedValue({ items: [event()], next_cursor: null, total: null })
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    _resetCooldownsForTest()
  })

  it('打开时读详情：标题、步骤、上下文；动作按钮按后端的 actions', async () => {
    const w = await open(detail())
    expect(net.job).toHaveBeenCalledWith('j', expect.anything())
    const text = w.text()
    expect(text).toContain('绝命毒师')
    expect(text).toContain('transfer')
    expect(text).toContain('1 / 4')
    expect(text).toContain('trace_1')
    expect(text).toContain('开始扫描')
    expect(w.findAll('[data-job-action]').map((b) => b.attributes('data-job-action'))).toEqual([
      'cancel',
    ])
  })

  it('动作的提示按回执说：重试是重新排队；已经在详情里，不再带「查看任务」', async () => {
    const w = await open(detail({ state: 'failed', actions: { retry: true } }))
    // 后端的重试回执 created 恒为 false（改的是原任务，不是新建）
    actions.retry.mockResolvedValue({
      job_id: 'j',
      state: 'queued',
      revision: 2,
      attempt_no: 2,
      created: false,
    })
    await w.find('[data-job-action="retry"]').trigger('click')
    await flushPromises()
    expect(toast.success).toHaveBeenCalledWith('重试任务：已重新排队', undefined)
  })

  it('步骤状态写中文：完成、未开始、已跳过、结果待核实，不露出 confirmed 这类原文', async () => {
    const w = await open(
      detail({
        steps: [
          { key: 'scan', state: 'confirmed', processed: 3, total: 3, error: null },
          { key: 'transfer', state: 'pending', processed: null, total: null, error: null },
          { key: 'notify', state: 'skipped', processed: null, total: null, error: null },
          { key: 'refresh', state: 'unknown', processed: null, total: null, error: null },
        ],
      }),
    )
    const row = (key: string) => w.find(`[data-step="${key}"]`).text()
    expect(row('scan')).toContain('完成')
    expect(row('transfer')).toContain('未开始')
    expect(row('notify')).toContain('已跳过')
    expect(row('refresh')).toContain('结果待核实')
    const steps = w.find('.jd-steps').text()
    for (const raw of ['confirmed', 'pending', 'skipped', 'unknown'])
      expect(steps).not.toContain(raw)
    expect(w.find('[data-step="scan"] .m-job-status').classes()).toContain('is-success')
  })

  it('取消以后重读详情', async () => {
    const job = detail()
    const w = await open(job)
    actions.cancel.mockResolvedValue({ job_id: 'j', state: 'cancel_requested', revision: 2 })
    await w.find('[data-job-action="cancel"]').trigger('click')
    await flushPromises()
    expect(actions.cancel).toHaveBeenCalledWith(job)
    expect(net.job).toHaveBeenCalledTimes(2)
  })

  it('调度台上的版本变大就重读详情；状态变了才重读事件，只是进度变了不重读', async () => {
    const board = reactive<Record<string, JobView>>({ j: detail({ revision: 2 }) })
    actions.findJob.mockImplementation((id: string) => board[id])
    await open(detail({ revision: 2 }))
    expect(net.jobEvents).toHaveBeenCalledTimes(1)

    net.job.mockResolvedValue(detail({ revision: 3 }))
    board.j = detail({ revision: 3 })
    await flushPromises()
    expect(net.job).toHaveBeenCalledTimes(2)
    expect(net.jobEvents).toHaveBeenCalledTimes(1)

    net.job.mockResolvedValue(detail({ revision: 4, state: 'cancel_requested' }))
    board.j = detail({ revision: 4, state: 'cancel_requested' })
    await flushPromises()
    expect(net.job).toHaveBeenCalledTimes(3)
    expect(net.jobEvents).toHaveBeenCalledTimes(2)
  })

  it('这个任务结束、移出调度台（完成、已取消不留）：详情重读一次，事件也跟着刷新', async () => {
    const board = reactive<Record<string, JobView>>({
      j: detail({ state: 'queued', revision: 2 }),
    })
    actions.findJob.mockImplementation((id: string) => board[id])
    const w = await open(detail({ state: 'queued', revision: 2 }))

    const none = { cancel: false, retry: false, resume: false, reprioritize: false }
    net.job.mockResolvedValue(detail({ state: 'succeeded', revision: 4, actions: none }))
    const finished = event({
      event_id: 2,
      event_type: 'job.finished',
      payload: { state: 'succeeded' },
    })
    net.jobEvents.mockResolvedValue({ items: [event(), finished], next_cursor: null, total: null })
    delete board.j
    await flushPromises()

    expect(net.job).toHaveBeenCalledTimes(2)
    expect(w.find('.jd-meta').text()).toContain('完成')
    expect(net.jobEvents).toHaveBeenCalledTimes(2)
    expect(w.text()).toContain('任务结束：完成')
  })

  it('操作、投递事件的状态写中文，不按任务状态翻译（任务状态表里没有 dispatched）', async () => {
    const items = [
      event({ event_id: 1, event_type: 'operation.updated', payload: { state: 'dispatched' } }),
      event({
        event_id: 2,
        event_type: 'operation.updated',
        code: 'OPERATION_OUTCOME_UNKNOWN',
        payload: { state: 'unknown' },
      }),
      event({ event_id: 3, event_type: 'delivery.updated', payload: { state: 'sent' } }),
    ]
    net.jobEvents.mockResolvedValue({ items, next_cursor: null, total: null })
    const w = await open(detail())
    const text = w.text()
    expect(text).toContain('操作更新：已发出')
    expect(text).toContain('操作更新：结果待核实')
    expect(text).toContain('投递更新：已发送')
    expect(text).not.toContain('dispatched')
  })

  it('取消要先确认，写明已保存的文件不会删；不确认就不发请求', async () => {
    const w = await open(detail())
    confirm.mockResolvedValueOnce(false)
    await w.find('[data-job-action="cancel"]').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith(
      expect.objectContaining({ message: expect.stringContaining('不会删掉') }),
    )
    expect(actions.cancel).not.toHaveBeenCalled()
  })

  it('恢复要填原因；取消输入就不发请求', async () => {
    const job = detail({
      state: 'waiting_review',
      actions: { cancel: true, retry: false, resume: true, reprioritize: false },
    })
    const w = await open(job)
    prompt.mockResolvedValueOnce(null)
    await w.find('[data-job-action="resume"]').trigger('click')
    await flushPromises()
    expect(actions.resume).not.toHaveBeenCalled()

    prompt.mockResolvedValueOnce('  已经人工核对  ')
    actions.resume.mockResolvedValue({ job_id: 'j', state: 'queued', revision: 3 })
    await w.find('[data-job-action="resume"]').trigger('click')
    await flushPromises()
    expect(actions.resume).toHaveBeenCalledWith(job, '已经人工核对')
  })

  it('投递回执：只有可重试的给重发按钮，重发带回执自己的 revision', async () => {
    const notify = makeDeliverySummary({
      event_id: 'n1',
      revision: 4,
      state: 'failed',
      actions: { retry: true },
    })
    const refresh = makeDeliverySummary({
      event_id: 'e1',
      state: 'sent',
      actions: { retry: false },
    })
    const w = await open(detail({ postprocess: { emby_refresh: [refresh], notify: [notify] } }))
    const buttons = w.findAll('[data-delivery-retry]')
    expect(buttons).toHaveLength(1)
    actions.retryDelivery.mockResolvedValue({ event_id: 'n1', revision: 5, state: 'pending' })
    await buttons[0].trigger('click')
    await flushPromises()
    expect(actions.retryDelivery).toHaveBeenCalledWith(
      { event_id: 'n1', revision: 4, job_id: 'j' },
      '通知',
    )
    expect(net.job).toHaveBeenCalledTimes(2)
  })

  it('被限流的动作倒计时：按钮写还要等几秒，到点前点不了', async () => {
    startCooldown(writeKey.job('cancel', 'j'), 7)
    startCooldown(writeKey.job('priority', 'j'), 4)
    startCooldown(writeKey.delivery('n1'), 3)
    const notify = makeDeliverySummary({
      event_id: 'n1',
      state: 'failed',
      actions: { retry: true },
    })
    const w = await open(
      detail({
        actions: { cancel: true, retry: true, reprioritize: true },
        postprocess: { emby_refresh: [], notify: [notify] },
      }),
    )
    const cancel = w.find<HTMLButtonElement>('[data-job-action="cancel"]')
    expect(cancel.text()).toBe('7 秒后可再试')
    expect(cancel.element.disabled).toBe(true)
    // 没被限流的动作照常能点
    const retry = w.find<HTMLButtonElement>('[data-job-action="retry"]')
    expect(retry.text()).toBe('重试')
    expect(retry.element.disabled).toBe(false)
    expect(w.find<HTMLSelectElement>('[data-job-action="priority"]').element.disabled).toBe(true)
    expect(w.find('[data-test="priority-cooldown"]').text()).toBe('4 秒后可再试')
    const resend = w.find<HTMLButtonElement>('[data-delivery-retry]')
    expect(resend.text()).toBe('3 秒后可再试')
    expect(resend.element.disabled).toBe(true)
  })

  it('部分完成时分别列出已完成、没完成和跳过的步骤', async () => {
    const w = await open(
      detail({
        state: 'partial_success',
        steps: [
          { key: 'scan', state: 'confirmed', processed: 3, total: 3, error: null },
          {
            key: 'transfer',
            state: 'failed',
            processed: 7,
            total: 16,
            error: { code: 'QUOTA_EXCEEDED' },
          },
          { key: 'notify', state: 'skipped', processed: null, total: null, error: null },
          { key: 'refresh', state: 'unknown', processed: null, total: null, error: null },
        ],
      }),
    )
    const box = w.find('[data-test="partial-summary"]')
    const done = box.find('[data-group="done"]').text()
    expect(done).toContain('scan')
    const failed = box.find('[data-group="failed"]').text()
    expect(failed).toContain('transfer')
    expect(failed).toContain('7 / 16')
    expect(failed).toContain('QUOTA_EXCEEDED')
    expect(failed).not.toContain('scan')
    expect(box.find('[data-group="skipped"]').text()).toContain('notify')
    // 结果待核实的步骤可能已经做完，不归到「没完成」
    expect(box.find('[data-group="unknown"]').text()).toContain('refresh')
    expect(failed).not.toContain('refresh')
  })

  it('部分完成但后端没给步骤时写明没有逐项明细；不是部分完成不显示这块', async () => {
    const partial = await open(detail({ state: 'partial_success', steps: [] }))
    expect(partial.find('[data-test="partial-summary"]').text()).toContain('没有逐项明细')
    partial.unmount()
    wrapper = null
    const done = await open(detail({ state: 'succeeded' }))
    expect(done.find('[data-test="partial-summary"]').exists()).toBe(false)
  })

  it('耗时分执行和总计（总计含排队等待）', async () => {
    const w = await open(detail({ active_duration_ms: 240_000, wall_duration_ms: 360_000 }))
    expect(w.find('[data-test="job-duration"]').text()).toBe('执行 4 分 · 总计 6 分')
  })

  it('显示当前阶段和进度（列表视图不带 progress，只有详情有）', async () => {
    const w = await open(
      detail({
        state: 'running',
        progress: { phase: 'transfer', processed: 7, total: 16, unit: 'files' },
      }),
    )
    expect(w.find('[data-test="job-progress"]').text()).toBe('阶段 transfer · 7 / 16 个文件')
  })

  it('没有进度时不留空行', async () => {
    const w = await open(detail({ progress: null }))
    expect(w.find('[data-test="job-progress"]').exists()).toBe(false)
  })

  it('还没有事件时直接说明，不显示「已加载 0 条」', async () => {
    net.jobEvents.mockResolvedValue({ items: [], next_cursor: null, total: null })
    const w = await open(detail())
    expect(w.find('[data-test="events-empty"]').text()).toBe('还没有事件')
    expect(w.text()).not.toContain('已加载 0 条')

    await w.find('select[data-events-level]').setValue('ERROR')
    await flushPromises()
    expect(w.find('[data-test="events-empty"]').text()).toBe('没有这个级别的事件')
  })

  it('事件日志可以按级别筛选', async () => {
    const w = await open(detail())
    await w.find('select[data-events-level]').setValue('ERROR')
    await flushPromises()
    expect(net.jobEvents).toHaveBeenLastCalledWith(
      'j',
      { after_event_id: undefined, limit: 50, level: 'ERROR' },
      expect.anything(),
    )
  })

  it('上次动作结果未知时提示，可以用同一个请求再试，也可以标记已核对', async () => {
    const job = detail()
    actions.intentFor.mockImplementation((action: string) =>
      action === 'cancel' ? { state: 'unknown', description: '取消任务：绝命毒师' } : undefined,
    )
    const w = await open(job)
    expect(w.text()).toContain('取消任务：绝命毒师')
    actions.resendIntent.mockResolvedValue({ job_id: 'j', state: 'cancel_requested', revision: 2 })
    await w.find('button[data-action="resend"]').trigger('click')
    await flushPromises()
    expect(actions.resendIntent).toHaveBeenCalledWith('cancel', 'j')
    expect(net.job).toHaveBeenCalledTimes(2)
    await w.find('button[data-action="dismiss"]').trigger('click')
    expect(actions.dismissIntent).toHaveBeenCalledWith('cancel', 'j')
  })

  it('没有选中任务时不显示', () => {
    wrapper = mount(JobDrawer, {
      props: { jobId: null, now: NOW },
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(net.job).not.toHaveBeenCalled()
  })
})
