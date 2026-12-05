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
  it('新建运行：受理只说进了队列；created=false 是同一任务已经在跑，只是关联上', () => {
    expect(receiptText('run', receipt())).toBe('已受理，进了队列')
    expect(receiptText('run', receipt({ created: false }))).toBe('已有任务在跑，已关联到它')
  })

  it('重试、恢复改的是原任务，后端回执的 created 恒为 false，不能说成「已有任务在跑」', () => {
    expect(receiptText('retry', receipt({ created: false }))).toBe('已重新排队')
    expect(receiptText('resume', receipt({ created: false }))).toBe('已恢复，进了队列')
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
    toastReceipt(toast, '重试任务', 'retry', receipt({ created: false }), open)
    const [message, opts] = toast.success.mock.calls[0]
    expect(message).toBe('重试任务：已重新排队')
    expect(opts.action.label).toBe('查看任务')
    opts.action.onClick()
    expect(open).toHaveBeenCalledWith('job_1')

    toastReceipt(toast, '恢复任务', 'resume', receipt({ created: false }))
    expect(toast.success).toHaveBeenLastCalledWith('恢复任务：已恢复，进了队列', undefined)
    expect(toast.info).not.toHaveBeenCalled()
  })

  it('只有新建运行关联到已有任务时用提示色，其余受理都是成功色', () => {
    const toast = { success: vi.fn(), info: vi.fn() }
    toastReceipt(toast, '立即运行', 'run', receipt({ created: false }))
    expect(toast.info).toHaveBeenCalledWith('立即运行：已有任务在跑，已关联到它', undefined)
    toastReceipt(
      toast,
      '取消任务',
      'cancel',
      receipt({ state: 'cancel_requested', created: false }),
    )
    expect(toast.success).toHaveBeenCalledWith('取消任务：已请求取消，核实完会停下', undefined)
    expect(toast.info).toHaveBeenCalledTimes(1)
  })
})
