import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import type { MediaEvent } from '@/api/media/events'
import type { SubscriptionView } from '@/types/media'
import { makeBatchRunItem, makeSubscription } from '../../../fixtures/media/subscriptions'

type Handler = (events: MediaEvent[]) => void
const stream = {
  subs: [] as Array<{ filter: unknown; handler: Handler }>,
  subscribe: vi.fn((filter: unknown, handler: Handler) => {
    const entry = { filter, handler }
    stream.subs.push(entry)
    return () => void (stream.subs = stream.subs.filter((s) => s !== entry))
  }),
  emit(events: Partial<MediaEvent>[]) {
    for (const s of stream.subs) s.handler(events as MediaEvent[])
  },
}
vi.mock('@/api/media/events', () => ({ useMediaEvents: () => stream }))

const api = { batchRunItems: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))
const tasks = { job: vi.fn() }
vi.mock('@/features/tasks/api', () => ({ useTasksApi: () => tasks }))

const cached: Record<string, SubscriptionView> = {}
const store = { find: vi.fn((id: string) => cached[id]), prefetch: vi.fn() }
vi.mock('@/features/subscriptions/store', () => ({ useSubscriptionsStore: () => store }))

const { default: BatchRunDrawer } =
  await import('@/features/subscriptions/components/BatchRunDrawer.vue')

let wrapper: VueWrapper | null = null
async function open(batchId: string | null = 'job_batch') {
  wrapper = mount(BatchRunDrawer, {
    props: { batchId },
    attachTo: document.body,
    global: { stubs: { teleport: true, RouterLink: RouterLinkStub } },
  })
  await flushPromises()
  return wrapper
}

describe('运行全部的结果抽屉', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    stream.subs = []
    for (const key of Object.keys(cached)) delete cached[key]
    cached.sub_a = makeSubscription({ subscription_id: 'sub_a', title: '绝命毒师' })
    tasks.job.mockResolvedValue({ job_id: 'job_batch', state: 'running' })
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    vi.useRealTimers()
  })

  it('读第一页和批次状态；逐项写名称、结果和原因，新建的一轮能点去任务中心；没缓存的订阅预读名称', async () => {
    api.batchRunItems.mockResolvedValue({
      items: [
        makeBatchRunItem({ subscription_id: 'sub_a', status: 'created', child_job_id: 'job_9' }),
        makeBatchRunItem({
          subscription_id: 'sub_zz',
          status: 'skipped',
          reason: 'SUBSCRIPTION_NOT_ACTIVE',
          child_job_id: null,
        }),
      ],
      next_cursor: null,
    })
    const w = await open()
    expect(api.batchRunItems).toHaveBeenCalledWith('job_batch', null, expect.any(AbortSignal))
    expect(w.find('[data-test="batch-state"]').text()).toContain('进行中')
    const rows = w.findAll('[data-test="batch-row"]')
    expect(rows[0].text()).toContain('绝命毒师')
    expect(rows[0].text()).toContain('已新建一轮')
    const links = rows[0].findAllComponents(RouterLinkStub)
    expect(links.map((l: { props: () => unknown }) => (l.props() as { to: string }).to)).toEqual([
      '/admin/subscriptions/sub_a',
      '/admin/tasks?job=job_9',
    ])
    expect(rows[1].text()).toContain('sub_zz')
    expect(rows[1].text()).toContain('订阅已不在启用状态')
    expect(store.prefetch).toHaveBeenCalledWith(['sub_zz'])
    expect(w.find('[data-test="batch-counts"]').text()).toBe(
      '新建 1 · 复用 0 · 跳过 1 · 失败 0 · 处理中 0',
    )
  })

  it('有下一页时加载更多接着读', async () => {
    api.batchRunItems
      .mockResolvedValueOnce({
        items: [makeBatchRunItem({ subscription_id: 'sub_a' })],
        next_cursor: 0,
      })
      .mockResolvedValueOnce({
        items: [makeBatchRunItem({ subscription_id: 'sub_b' })],
        next_cursor: null,
      })
    const w = await open()
    await w.find('[data-test="batch-more"]').trigger('click')
    await flushPromises()
    expect(api.batchRunItems.mock.calls[1][1]).toBe(0)
    expect(w.findAll('[data-test="batch-row"]')).toHaveLength(2)
    expect(w.find('[data-test="batch-more"]').exists()).toBe(false)
  })

  it('批次任务有进展时攒 1 秒从头重读同样多的行；结束后写最终状态', async () => {
    api.batchRunItems
      .mockResolvedValueOnce({ items: [makeBatchRunItem({ status: null })], next_cursor: 0 })
      .mockResolvedValueOnce({
        items: [makeBatchRunItem({ subscription_id: 'sub_b', status: null })],
        next_cursor: null,
      })
    const w = await open()
    await w.find('[data-test="batch-more"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="batch-counts"]').text()).toContain('处理中 2')
    vi.useFakeTimers()
    api.batchRunItems
      .mockResolvedValueOnce({ items: [makeBatchRunItem({ status: 'created' })], next_cursor: 0 })
      .mockResolvedValueOnce({
        items: [
          makeBatchRunItem({
            subscription_id: 'sub_b',
            status: 'failed',
            reason: 'REVISION_CONFLICT',
          }),
        ],
        next_cursor: null,
      })
    stream.emit([
      {
        event_type: 'job.updated',
        job_id: 'job_batch',
        payload: { state: 'running', revision: 3 },
      },
      {
        event_type: 'job.finished',
        job_id: 'job_batch',
        payload: { state: 'partial_success', revision: 4 },
      },
    ])
    await vi.advanceTimersByTimeAsync(1_000)
    expect(api.batchRunItems).toHaveBeenCalledTimes(4)
    expect(api.batchRunItems.mock.calls[2][1]).toBeNull()
    expect(api.batchRunItems.mock.calls[3][1]).toBe(0)
    expect(w.find('[data-test="batch-counts"]').text()).toBe(
      '新建 1 · 复用 0 · 跳过 0 · 失败 1 · 处理中 0',
    )
    expect(w.find('[data-test="batch-state"]').text()).toContain('部分完成')
  })

  it('只订阅这个批次的事件；关闭后退订', async () => {
    api.batchRunItems.mockResolvedValue({ items: [], next_cursor: null })
    const w = await open()
    expect(stream.subscribe.mock.calls[0][0]).toMatchObject({ jobId: 'job_batch' })
    await w.setProps({ batchId: null })
    expect(stream.subs).toHaveLength(0)
  })
})
