// features/media/receipt.ts —— 202 回执的提示（设计 4.3、第 7 节 ReceiptToast）
// 202 只表示受理：说「进了队列」，不说「已开始」「已完成」；created=false 表示同一任务已经在跑，
// 这次只是关联上。提示带「查看任务」，点了打开这个任务的详情；已经在详情里就不带。
import type { ReceiptView } from '@/types/media'

export type ReceiptAction = 'cancel' | 'retry' | 'resume' | 'priority' | 'run'

type Receipt = Pick<ReceiptView, 'job_id' | 'state' | 'created'>

export function receiptText(action: ReceiptAction, receipt: Receipt): string {
  if (action === 'cancel')
    return receipt.state === 'cancelled' ? '已取消' : '已请求取消，核实完会停下'
  if (action === 'priority') return '优先级已调整'
  return receipt.created === false ? '已有任务在跑，已关联到它' : '已受理，进了队列'
}

interface ToastLike {
  success: (message: string, opts?: { action?: { label: string; onClick: () => void } }) => unknown
  info: (message: string, opts?: { action?: { label: string; onClick: () => void } }) => unknown
}

/** openJob 不传就不带「查看任务」（例如已经在这个任务的详情抽屉里） */
export function toastReceipt(
  toast: ToastLike,
  label: string,
  action: ReceiptAction,
  receipt: Receipt,
  openJob?: (jobId: string) => void,
): void {
  const message = `${label}：${receiptText(action, receipt)}`
  const opts = openJob
    ? { action: { label: '查看任务', onClick: () => openJob(receipt.job_id) } }
    : undefined
  if (receipt.created === false) toast.info(message, opts)
  else toast.success(message, opts)
}
