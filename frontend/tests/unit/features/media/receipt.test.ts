import { describe, expect, it, vi } from 'vitest'
import { receiptText, toastReceipt } from '@/features/media/receipt'

const receipt = (over: Record<string, unknown> = {}) => ({
  job_id: 'job_1',
  state: 'queued',
  attempt_no: 2,
  revision: 5,
  created: true,
  ...over,
})

describe('202 回执的说法', () => {
  it('受理只说进了队列；created=false 是同一任务已经在跑，只是关联上', () => {
    expect(receiptText('retry', receipt())).toBe('已受理，进了队列')
    expect(receiptText('resume', receipt({ created: false }))).toBe('已有任务在跑，已关联到它')
  })

  it('取消分「已取消」和「已请求取消」；改优先级直接写已调整', () => {
    expect(receiptText('cancel', receipt({ state: 'cancelled' }))).toBe('已取消')
    expect(receiptText('cancel', receipt({ state: 'cancel_requested' }))).toBe(
      '已请求取消，核实完会停下',
    )
    expect(receiptText('priority', receipt())).toBe('优先级已调整')
  })

  it('提示带「查看任务」；已经在这个任务的详情里就不带', () => {
    const toast = { success: vi.fn(), info: vi.fn() }
    const open = vi.fn()
    toastReceipt(toast, '重试任务', 'retry', receipt(), open)
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('重试任务：已受理，进了队列')
    expect(opts.action.label).toBe('查看任务')
    opts.action.onClick()
    expect(open).toHaveBeenCalledWith('job_1')

    toastReceipt(toast, '恢复任务', 'resume', receipt({ created: false }))
    expect(toast.info).toHaveBeenCalledWith('恢复任务：已有任务在跑，已关联到它', undefined)
  })
})
