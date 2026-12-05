import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { formatDateTime } from '@/utils/format'
import { _resetCooldownsForTest, startCooldown } from '@/api/media/cooldown'
import { writeKey } from '@/features/tasks/writeKeys'
import { makeDelivery, makeJob } from '../../../fixtures/media/jobs'

const net = { jobs: vi.fn(), deliveries: vi.fn(), delivery: vi.fn() }
vi.mock('@/features/tasks/api', () => ({ useTasksApi: () => net }))

const storeActions = { retryDelivery: vi.fn() }
const useFakeTasks = defineStore('tasks-history-test', () => ({ ...storeActions }))
vi.mock('@/features/tasks/store', () => ({ useTasksStore: () => useFakeTasks() }))

const toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))

const { default: HistoryTable } = await import('@/features/tasks/components/HistoryTable.vue')
const { default: DeliveryList } = await import('@/features/tasks/components/DeliveryList.vue')

const NOW = Date.parse('2026-12-04T12:00:00Z')
const page = <T>(items: T[], next: string | null = null) => ({
  items,
  next_cursor: next,
  total: null,
})

let wrapper: VueWrapper | null = null

describe('历史表', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    vi.useFakeTimers()
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    vi.useRealTimers()
  })

  it('读 view=history；点一行打开详情；改状态筛选从头读', async () => {
    const done = makeJob({ job_id: 'h1', state: 'succeeded', finished_at: '2026-12-04T11:00:00Z' })
    net.jobs.mockResolvedValue(page([done]))
    wrapper = mount(HistoryTable, { props: { refreshKey: 0, now: NOW } })
    await flushPromises()
    expect(net.jobs).toHaveBeenCalledWith(
      {
        view: 'history',
        limit: 50,
        cursor: null,
        state: undefined,
        kind: undefined,
        origin: undefined,
        q: undefined,
      },
      expect.anything(),
    )
    expect(wrapper.text()).toContain('绝命毒师')
    expect(wrapper.text()).toContain('后台')
    await wrapper.find('[data-history-row="h1"] button').trigger('click')
    expect(wrapper.emitted('open')).toEqual([['h1']])

    await wrapper.find('select[data-filter="state"]').setValue('failed')
    await flushPromises()
    expect(net.jobs).toHaveBeenLastCalledWith(
      expect.objectContaining({ view: 'history', state: 'failed', cursor: null }),
      expect.anything(),
    )
  })

  it('来源筛选的选项是后端的取值：选 TG Bot 发 origin=tg', async () => {
    net.jobs.mockResolvedValue(page([]))
    wrapper = mount(HistoryTable, { props: { refreshKey: 0, now: NOW } })
    await flushPromises()
    const select = wrapper.find('select[data-filter="origin"]')
    const values = select.findAll('option').map((o) => o.attributes('value'))
    expect(values).toEqual([
      '',
      'admin_api',
      'tg',
      'forward',
      'rex',
      'hotlist',
      'scheduler',
      'import',
      'system',
    ])
    await select.setValue('tg')
    await flushPromises()
    expect(net.jobs).toHaveBeenLastCalledWith(
      expect.objectContaining({ view: 'history', origin: 'tg', cursor: null }),
      expect.anything(),
    )
  })

  it('关键词按任务名或任务 ID 搜：停手 350 毫秒后从头读，回车立刻搜；前后空白不算', async () => {
    net.jobs.mockResolvedValue(page([]))
    wrapper = mount(HistoryTable, { props: { refreshKey: 0, now: NOW } })
    await flushPromises()
    const input = wrapper.find('input[data-filter="q"]')
    await input.setValue('  绝命  ')
    await vi.advanceTimersByTimeAsync(300)
    expect(net.jobs).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(50)
    expect(net.jobs).toHaveBeenCalledTimes(2)
    expect(net.jobs).toHaveBeenLastCalledWith(
      expect.objectContaining({ view: 'history', q: '绝命', cursor: null }),
      expect.anything(),
    )
    // 只多了空白，关键词没变，不重读
    await input.setValue('绝命 ')
    await vi.advanceTimersByTimeAsync(400)
    expect(net.jobs).toHaveBeenCalledTimes(2)

    await input.setValue('job_9')
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(net.jobs).toHaveBeenCalledTimes(3)
    expect(net.jobs.mock.lastCall?.[0].q).toBe('job_9')

    // 清空以后不带关键词
    await input.setValue('   ')
    await vi.advanceTimersByTimeAsync(400)
    expect(net.jobs).toHaveBeenCalledTimes(4)
    expect(net.jobs.mock.lastCall?.[0].q).toBeUndefined()
  })

  it('结束时间悬停看绝对时间；耗时分执行和总计', async () => {
    const done = makeJob({
      job_id: 'h1',
      state: 'succeeded',
      finished_at: '2026-12-04T11:00:00Z',
      active_duration_ms: 70_000,
      wall_duration_ms: 90_000,
    })
    net.jobs.mockResolvedValue(page([done]))
    wrapper = mount(HistoryTable, { props: { refreshKey: 0, now: NOW } })
    await flushPromises()
    const row = wrapper.find('[data-history-row="h1"]')
    const time = row.find('time')
    expect(time.text()).toBe('1 小时前')
    expect(time.attributes('title')).toBe(formatDateTime('2026-12-04T11:00:00Z'))
    expect(row.text()).toContain('执行 1 分 10 秒 · 总计 1 分 30 秒')
  })

  it('有任务结束时（refreshKey 变了）过一会儿重读第一页', async () => {
    net.jobs.mockResolvedValue(page([makeJob({ job_id: 'h1', state: 'succeeded' })]))
    wrapper = mount(HistoryTable, { props: { refreshKey: 0, now: NOW } })
    await flushPromises()
    await wrapper.setProps({ refreshKey: 1 })
    await wrapper.setProps({ refreshKey: 2 })
    expect(net.jobs).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(3000)
    expect(net.jobs).toHaveBeenCalledTimes(2)
  })

  it('已经翻到后面几页时不自动刷新，免得把用户的位置冲掉', async () => {
    net.jobs.mockResolvedValueOnce(page([makeJob({ job_id: 'h1', state: 'succeeded' })], 'c2'))
    net.jobs.mockResolvedValueOnce(page([makeJob({ job_id: 'h2', state: 'failed' })]))
    wrapper = mount(HistoryTable, { props: { refreshKey: 0, now: NOW } })
    await flushPromises()
    await wrapper.find('[data-test="load-more"]').trigger('click')
    await flushPromises()
    expect(net.jobs).toHaveBeenCalledTimes(2)
    await wrapper.setProps({ refreshKey: 1 })
    await vi.advanceTimersByTimeAsync(3000)
    expect(net.jobs).toHaveBeenCalledTimes(2)
  })
})

describe('投递记录', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('可重试的才给重发；重发后重读这一条', async () => {
    const failed = makeDelivery({
      event_id: 'd1',
      revision: 3,
      state: 'failed',
      actions: { retry: true },
    })
    const sent = makeDelivery({ event_id: 'd2', state: 'sent', actions: { retry: false } })
    net.deliveries.mockResolvedValue(page([failed, sent]))
    net.delivery.mockResolvedValue({
      ...failed,
      state: 'pending',
      revision: 4,
      actions: { retry: false },
    })
    storeActions.retryDelivery.mockResolvedValue({ event_id: 'd1', revision: 4, state: 'pending' })
    wrapper = mount(DeliveryList, { props: { now: NOW } })
    await flushPromises()

    const buttons = wrapper.findAll('[data-delivery-retry]')
    expect(buttons).toHaveLength(1)
    await buttons[0].trigger('click')
    await flushPromises()
    expect(storeActions.retryDelivery).toHaveBeenCalledWith(
      { event_id: 'd1', revision: 3, job_id: 'job_1' },
      '通知',
    )
    expect(net.delivery).toHaveBeenCalledWith('d1')
    expect(wrapper.find('[data-delivery="d1"]').text()).toContain('等待发送')
  })

  it('重发被限流时按钮倒计时，到点前点不了', async () => {
    const failed = makeDelivery({ event_id: 'd1', state: 'failed', actions: { retry: true } })
    net.deliveries.mockResolvedValue(page([failed]))
    startCooldown(writeKey.delivery('d1'), 8)
    wrapper = mount(DeliveryList, { props: { now: NOW } })
    await flushPromises()
    const button = wrapper.find<HTMLButtonElement>('[data-delivery-retry]')
    expect(button.text()).toBe('8 秒后可再试')
    expect(button.element.disabled).toBe(true)
    _resetCooldownsForTest()
  })

  it('结果未知的投递只显示证据，不给重发', async () => {
    const unsure = makeDelivery({
      event_id: 'd3',
      state: 'unknown',
      actions: { retry: false },
      error: { code: 'DELIVERY_OUTCOME_UNKNOWN', message: '发送后没收到确认' },
      parts: [
        {
          part_id: 'p1',
          channel: 'telegram',
          state: 'unknown',
          message_id: null,
          code: 'TIMEOUT',
          retryable: false,
        },
      ],
    })
    net.deliveries.mockResolvedValue(page([unsure]))
    wrapper = mount(DeliveryList, { props: { now: NOW } })
    await flushPromises()
    const row = wrapper.find('[data-delivery="d3"]')
    expect(row.text()).toContain('结果未知')
    expect(row.text()).toContain('DELIVERY_OUTCOME_UNKNOWN')
    expect(row.text()).toContain('TIMEOUT')
    expect(row.find('[data-delivery-retry]').exists()).toBe(false)
    // 结果未知不是失败：证据行和状态一样标成「未知」（琥珀色），不按失败标红
    expect(row.find('.tc-delivery-error').classes()).toContain('is-unknown')
  })

  it('按状态和类型筛选', async () => {
    net.deliveries.mockResolvedValue(page([]))
    wrapper = mount(DeliveryList, { props: { now: NOW } })
    await flushPromises()
    await wrapper.find('select[data-filter="state"]').setValue('failed')
    await wrapper.find('select[data-filter="kind"]').setValue('emby.refresh')
    await flushPromises()
    expect(net.deliveries).toHaveBeenLastCalledWith(
      { limit: 50, cursor: null, state: 'failed', kind: 'emby.refresh' },
      expect.anything(),
    )
  })
})
