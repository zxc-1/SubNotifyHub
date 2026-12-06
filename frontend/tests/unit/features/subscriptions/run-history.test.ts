import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { makeJob } from '../../../fixtures/media/jobs'

const api = { runs: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))

const { default: RunHistory } = await import('@/features/subscriptions/components/RunHistory.vue')

const NOW = Date.parse('2026-12-04T12:00:00Z')

describe('订阅的运行记录', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('每一轮写状态、结果、保存了什么、从哪触发、什么时候；点了打开任务详情', async () => {
    api.runs.mockResolvedValue({
      items: [
        makeJob({
          job_id: 'job_2',
          state: 'succeeded',
          created_at: '2026-12-04T10:00:00Z',
          finished_at: '2026-12-04T10:05:00Z',
          context: { ...makeJob().context, origin: 'scheduler' },
          result: { outcome: 'updated' },
          effects: { verified_files: 3, committed_artifacts: 3, unknown_operations: 1 },
        }),
        makeJob({
          job_id: 'job_1',
          state: 'failed',
          created_at: '2026-12-03T12:00:00Z',
          error: { code: 'TARGET_SPACE_LOW', message: '网盘剩余空间不足' },
        }),
      ],
      next_cursor: 'c2',
      total: null,
    })
    const w = mount(RunHistory, { props: { subscriptionId: 'sub_1', now: NOW, reloadKey: 0 } })
    await flushPromises()
    expect(api.runs).toHaveBeenCalledWith(
      'sub_1',
      { cursor: null, limit: 20 },
      expect.any(AbortSignal),
    )
    const rows = w.findAll('[data-run]')
    expect(rows[0].text()).toContain('完成')
    expect(rows[0].text()).toContain('有更新')
    expect(rows[0].text()).toContain('保存 3 个文件')
    expect(rows[0].text()).toContain('STRM 3')
    expect(rows[0].text()).toContain('1 项待核实')
    expect(rows[0].text()).toContain('定时')
    expect(rows[0].text()).toContain('2 小时前')
    expect(rows[1].text()).toContain('失败')
    expect(rows[1].text()).toContain('网盘剩余空间不足')
    await rows[0].trigger('click')
    expect(w.emitted('open')).toEqual([['job_2']])
    expect(w.find('[data-test="load-more"]').exists()).toBe(true)
  })

  it('读失败写明并给重试', async () => {
    api.runs
      .mockRejectedValueOnce(new Error('断网'))
      .mockResolvedValue({ items: [], next_cursor: null, total: null })
    const w = mount(RunHistory, { props: { subscriptionId: 'sub_1', now: NOW, reloadKey: 0 } })
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('运行记录没读到')
    await w.find('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(api.runs).toHaveBeenCalledTimes(2)
    expect(w.find('[data-test="runs-empty"]').exists()).toBe(true)
  })

  it('订阅类任务结束（reloadKey 变了）就从头重读；一轮都没跑过时写明', async () => {
    api.runs.mockResolvedValue({ items: [], next_cursor: null, total: null })
    const w = mount(RunHistory, { props: { subscriptionId: 'sub_1', now: NOW, reloadKey: 0 } })
    await flushPromises()
    expect(w.find('[data-test="runs-empty"]').text()).toContain('还没跑过')
    await w.setProps({ reloadKey: 1 })
    await flushPromises()
    expect(api.runs).toHaveBeenCalledTimes(2)
  })
})
