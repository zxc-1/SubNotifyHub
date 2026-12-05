import { afterEach, describe, expect, it } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import { formatDateTime } from '@/utils/format'
import { _resetCooldownsForTest, startCooldown } from '@/api/media/cooldown'
import JobStatus from '@/features/media/components/JobStatus.vue'
import JobCard from '@/features/tasks/components/JobCard.vue'
import ExternalTaskCard from '@/features/tasks/components/ExternalTaskCard.vue'
import SchedulerBar from '@/features/tasks/components/SchedulerBar.vue'
import QueueList from '@/features/tasks/components/QueueList.vue'
import { ZOMBIE_STALE_MINUTES, writeKey } from '@/features/tasks/writeKeys'
import { makeDedupTask, makeHealth, makeJob, makeRapidTask } from '../../../fixtures/media/jobs'

const NOW = Date.parse('2026-12-04T12:00:00Z')
const global = { stubs: { RouterLink: RouterLinkStub } }

// 倒计时是模块级状态，每个用例结束都清掉，免得漏到下一个
afterEach(() => _resetCooldownsForTest())

describe('JobCard', () => {
  it('需要处理：写原因，只给一个推荐动作；点标题打开详情', async () => {
    const job = makeJob({
      job_id: 'f',
      state: 'failed',
      error: { code: 'LEASE_LOST', message: '执行租约丢失' },
      actions: { retry: true, cancel: false },
    })
    const wrapper = mount(JobCard, { props: { job, mode: 'attention', now: NOW } })
    expect(wrapper.text()).toContain('执行租约丢失（LEASE_LOST）')
    const buttons = wrapper.findAll('[data-action]')
    expect(buttons.map((b) => b.attributes('data-action'))).toEqual(['retry'])
    await buttons[0].trigger('click')
    expect(wrapper.emitted('act')).toEqual([[job, 'retry']])
    expect(wrapper.emitted('open')).toBeUndefined()
    await wrapper.find('.tc-job-main').trigger('click')
    expect(wrapper.emitted('open')).toEqual([[job]])
  })

  it('动作被限流时按钮倒计时并禁用', () => {
    startCooldown('retry:f', 9)
    const job = makeJob({ job_id: 'f', state: 'failed', actions: { retry: true } })
    const card = mount(JobCard, { props: { job, mode: 'attention', now: NOW } })
    const button = card.find<HTMLButtonElement>('[data-action="retry"]')
    expect(button.text()).toBe('9 秒后可再试')
    expect(button.element.disabled).toBe(true)
  })

  it('相对时间悬停看绝对时间；进行中的卡悬停看执行和总计', () => {
    const failed = makeJob({ state: 'failed', finished_at: '2026-12-04T11:30:00Z' })
    const card = mount(JobCard, { props: { job: failed, mode: 'attention', now: NOW } })
    const time = card.find('time')
    expect(time.text()).toBe('30 分钟前')
    expect(time.attributes('datetime')).toBe('2026-12-04T11:30:00Z')
    expect(time.attributes('title')).toBe(formatDateTime('2026-12-04T11:30:00Z'))

    const running = makeJob({ active_duration_ms: 240_000, wall_duration_ms: 360_000 })
    const live = mount(JobCard, { props: { job: running, mode: 'running', now: NOW } })
    expect(live.find('.tc-job-meta').attributes('title')).toBe('执行 4 分 · 总计 6 分')
  })

  it('进行中：显示阶段和进度条；后端允许才给取消', () => {
    const job = makeJob({
      progress: { phase: 'scan', processed: 5, total: 20, unit: 'files' },
      actions: { cancel: true },
    })
    const wrapper = mount(JobCard, { props: { job, mode: 'running', now: NOW } })
    expect(wrapper.text()).toContain('5 / 20 个文件')
    expect(wrapper.find('.tc-progress i').attributes('style')).toContain('width: 25%')
    expect(wrapper.find('[data-action="cancel"]').exists()).toBe(true)

    const locked = mount(JobCard, {
      props: { job: makeJob({ actions: { cancel: false } }), mode: 'running', now: NOW },
    })
    expect(locked.find('[data-action]').exists()).toBe(false)
  })
})

describe('ExternalTaskCard', () => {
  it('秒传卡：状态、字节进度、去秒传页的链接；能取消才给按钮', async () => {
    const task = makeRapidTask({ progress_bytes: 25, total_bytes: 100 })
    const wrapper = mount(ExternalTaskCard, { props: { task }, global })
    expect(wrapper.text()).toContain('夸克转存')
    // 和同一道里的媒体任务卡用同一种状态标签
    const status = wrapper.findComponent(JobStatus)
    expect(status.text()).toBe('上传中')
    expect(status.classes()).toContain('is-info')
    expect(wrapper.findComponent(RouterLinkStub).props('to')).toBe('/admin/rapid')
    await wrapper.find('[data-action="cancel"]').trigger('click')
    expect(wrapper.emitted('cancel')).toEqual([[task]])
  })

  it('失败了能重试的给「重试」，不给取消', async () => {
    const task = makeRapidTask({ native_state: 'failed', actions: { cancel: false, retry: true } })
    const wrapper = mount(ExternalTaskCard, { props: { task }, global })
    expect(wrapper.find('[data-action="cancel"]').exists()).toBe(false)
    await wrapper.find('[data-action="retry"]').trigger('click')
    expect(wrapper.emitted('retry')).toEqual([[task]])
  })

  it('取消、重试被限流时按钮倒计时并禁用', () => {
    const failed = makeRapidTask({
      native_state: 'failed',
      actions: { cancel: false, retry: true },
    })
    startCooldown(writeKey.external('rapid', 'retry', failed.task_id), 6)
    const retry = mount(ExternalTaskCard, {
      props: { task: failed },
      global,
    }).find<HTMLButtonElement>('[data-action="retry"]')
    expect(retry.text()).toBe('6 秒后可再试')
    expect(retry.element.disabled).toBe(true)

    const scanning = makeDedupTask()
    startCooldown(writeKey.external('dedup', 'cancel', scanning.task_id), 5)
    const cancel = mount(ExternalTaskCard, {
      props: { task: scanning },
      global,
    }).find<HTMLButtonElement>('[data-action="cancel"]')
    expect(cancel.text()).toBe('5 秒后可再试')
    expect(cancel.element.disabled).toBe(true)
  })

  it('去重卡：链到重复清理页；不能取消时没有按钮', () => {
    const task = makeDedupTask({ actions: { cancel: false, retry: false } })
    const wrapper = mount(ExternalTaskCard, { props: { task }, global })
    expect(wrapper.text()).toContain('重复检测扫描')
    expect(wrapper.findComponent(RouterLinkStub).props('to')).toBe('/admin/dedup')
    expect(wrapper.find('[data-action="cancel"]').exists()).toBe(false)
  })
})

describe('SchedulerBar', () => {
  it('显示调度信息；点开关只发出请求，开关状态跟着服务端走', async () => {
    const health = makeHealth({ stale_lease_count: 1 })
    const wrapper = mount(SchedulerBar, { props: { health, now: NOW } })
    expect(wrapper.find('[data-fact="stale"]').classes()).toContain('is-warning')
    const queue = wrapper.find<HTMLInputElement>('[data-control="queue"]')
    await queue.trigger('click')
    expect(wrapper.emitted('set-queue')).toEqual([[{ paused: true }]])
    expect(queue.element.checked).toBe(false)

    await wrapper.find('[data-control="scheduler"]').trigger('click')
    expect(wrapper.emitted('set-queue')?.[1]).toEqual([{ scheduler_paused: true }])
    await wrapper.find('[data-action="cleanup"]').trigger('click')
    expect(wrapper.emitted('cleanup')).toHaveLength(1)
  })

  it('执行中写「正在跑的 / 任务设置里的同时执行数」', () => {
    const health = makeHealth({ job_counts: { running: 1 }, worker: { active: 2, capacity: 1, last_tick_at: null } })
    const wrapper = mount(SchedulerBar, { props: { health, now: NOW, capacity: 1 } })
    expect(wrapper.find('[data-fact="running"] dd').text()).toBe('1 / 1')
  })

  it('暂停开关、清理被限流时倒计时，到点前点不了', () => {
    startCooldown(writeKey.queue, 4)
    startCooldown(writeKey.cleanup(ZOMBIE_STALE_MINUTES), 9)
    const wrapper = mount(SchedulerBar, { props: { health: makeHealth(), now: NOW } })
    expect(wrapper.find<HTMLInputElement>('[data-control="queue"]').element.disabled).toBe(true)
    expect(wrapper.find<HTMLInputElement>('[data-control="scheduler"]').element.disabled).toBe(true)
    expect(wrapper.find('[data-test="queue-cooldown"]').text()).toBe('4 秒后可再试')
    const cleanup = wrapper.find<HTMLButtonElement>('[data-action="cleanup"]')
    expect(cleanup.text()).toBe('9 秒后可再试')
    expect(cleanup.element.disabled).toBe(true)
  })

  it('健康信息没读到时显示错误', () => {
    const wrapper = mount(SchedulerBar, {
      props: { health: null, error: new Error('boom'), now: NOW },
    })
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    expect(wrapper.find('[data-control="queue"]').exists()).toBe(false)
  })
})

describe('QueueList', () => {
  it('排队按顺序标位置；能改优先级的才给选择；延后的折叠显示条数', async () => {
    const a = makeJob({ job_id: 'a', state: 'queued', actions: { reprioritize: true } })
    const b = makeJob({ job_id: 'b', state: 'queued', actions: { reprioritize: false } })
    const later = makeJob({
      job_id: 'later',
      state: 'waiting_retry',
      available_at: '2026-12-04T12:10:00Z',
    })
    const wrapper = mount(QueueList, { props: { queued: [a, b], delayed: [later], now: NOW } })
    const rows = wrapper.findAll('[data-queue-row]')
    expect(rows.map((r) => r.find('.tc-pos').text())).toEqual(['1', '2'])
    expect(rows[0].find('select').exists()).toBe(true)
    expect(rows[1].find('select').exists()).toBe(false)

    await rows[0].find('select').setValue('80')
    expect(wrapper.emitted('priority')).toEqual([[a, 80]])
    expect(wrapper.find('details summary').text()).toContain('延后 1')
    expect(wrapper.find('details').text()).toContain('10 分钟后')
    expect(wrapper.find('details .tc-when').attributes('title')).toBe(
      formatDateTime('2026-12-04T12:10:00Z'),
    )
  })

  it('改优先级被限流时选择框锁住，写还要等几秒', () => {
    const a = makeJob({ job_id: 'a', state: 'queued', actions: { reprioritize: true } })
    const b = makeJob({ job_id: 'b', state: 'queued', actions: { reprioritize: true } })
    startCooldown(writeKey.job('priority', 'a'), 6)
    const wrapper = mount(QueueList, { props: { queued: [a, b], delayed: [], now: NOW } })
    const [rowA, rowB] = wrapper.findAll('[data-queue-row]')
    expect(rowA.find<HTMLSelectElement>('select').element.disabled).toBe(true)
    expect(rowA.find('[data-test="priority-cooldown"]').text()).toBe('6 秒后可再试')
    expect(rowB.find<HTMLSelectElement>('select').element.disabled).toBe(false)
    expect(rowB.find('[data-test="priority-cooldown"]').exists()).toBe(false)
  })

  it('暂停领取时在排队上面写明：恢复领取后才会开始；没有排队的就不写', () => {
    const a = makeJob({ job_id: 'a', state: 'queued' })
    const paused = mount(QueueList, { props: { queued: [a], delayed: [], now: NOW, paused: true } })
    expect(paused.find('[data-test="queue-paused"]').text()).toBe(
      '已暂停领取：下面的任务要恢复领取后才会开始',
    )
    const empty = mount(QueueList, { props: { queued: [], delayed: [], now: NOW, paused: true } })
    expect(empty.find('[data-test="queue-paused"]').exists()).toBe(false)
    const running = mount(QueueList, { props: { queued: [a], delayed: [], now: NOW } })
    expect(running.find('[data-test="queue-paused"]').exists()).toBe(false)
  })

  it('位置按显示顺序标；queue_position 只是读列表那一刻的值，改完优先级会和别的任务重号', () => {
    // 真实后端上把第 2 个调成最高：它的详情已经是 1，另一个还停在上次读到的 1
    const raised = makeJob({ job_id: 'raised', state: 'queued', priority: 100, queue_position: 1 })
    const other = makeJob({ job_id: 'other', state: 'queued', priority: 50, queue_position: 1 })
    const unread = makeJob({ job_id: 'unread', state: 'queued', queue_position: null })
    const wrapper = mount(QueueList, {
      props: { queued: [raised, other, unread], delayed: [], now: NOW },
    })
    const positions = wrapper.findAll('[data-queue-row] .tc-pos').map((p) => p.text())
    expect(positions).toEqual(['1', '2', '3'])
  })
})
