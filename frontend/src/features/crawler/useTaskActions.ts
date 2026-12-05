// features/crawler/useTaskActions.ts —— 任务卡片墙与「正在抓取」共用的运行 / 启停动作（含结果提示）

import { useToast } from '@/composables/useToast'
import { useCrawlerStore, type BusyRetry, type RunTaskResult } from './store'
import type { Task } from './api'

function waitText(seconds: number): string {
  return seconds < 60 ? `${seconds} 秒` : `${Math.ceil(seconds / 60)} 分钟`
}

/** 挡住这次立即运行的那一轮怎么称呼，和后端 busy_run_owner 一致 */
function busyOwner(r: RunTaskResult): string {
  return r.busyManual ? '上一轮立即运行' : '定时抓取'
}

/** 那一轮只在等重试：说几个页面、多久后重试（后端已提前的说「已提前」），和后端 PlanRunBusyError.user_message 一致 */
function retryNotice(name: string, owner: string, retry: BusyRetry): string {
  let when = retry.inS <= 5 ? '马上重试' : `约 ${waitText(retry.inS)}后重试`
  if (retry.expedited) when = retry.inS <= 5 ? '已改为马上重试' : `已提前到${when}`
  return `「${name}」的${owner}有 ${retry.jobs} 个页面抓失败在等重试，${when}，这次不会重复抓`
}

function busyNotice(name: string, r: RunTaskResult): string {
  if (r.retry) return retryNotice(name, busyOwner(r), r.retry)
  if (r.busyManual) return `「${name}」的上一轮立即运行还在后台抓取，这次不会重复抓，跑完后任务卡会自动更新`
  return `「${name}」的定时抓取还在进行，这次不会重复抓，跑完后任务卡会自动更新`
}

export function useTaskActions() {
  const store = useCrawlerStore()
  const toast = useToast()

  async function runTask(task: Pick<Task, 'id' | 'name'>): Promise<void> {
    // 已提交还没结果时再点，后端会再排一轮同样的抓取（卡片按钮已禁用，这里兜住其它入口）
    if (store.pendingRuns.has(task.id)) {
      toast.info(`「${task.name}」已提交，等待开始`)
      return
    }
    toast.info(`▶ 任务「${task.name}」已开始`)
    const r = await store.runTask(task.id)
    if (r.busy) toast.info(busyNotice(task.name, r))
    else if (r.stranded) toast.info(`「${task.name}」这一轮没跑完：剩下的任务要等采集服务运行时才会继续`)
    else if (r.running) toast.info(`「${task.name}」还在后台抓取，跑完后任务卡会自动更新`)
    else if (r.ok) toast.success(`完成，抓到 ${r.got ?? 0} 条`)
    else toast.error(`运行失败：${r.detail ?? '未知错误'}`)
  }

  async function toggleTask(task: Pick<Task, 'id'>, enabled: boolean): Promise<void> {
    const r = await store.toggleTask(task.id, enabled)
    if (!r.ok) toast.error(`切换失败：${r.detail ?? '未知错误'}`)
  }

  return { runTask, toggleTask }
}

/** 把任务卡片墙滚进视口（「只看失败」/ 翻页后），尊重减少动态效果偏好 */
export function revealTasksGrid(): void {
  if (typeof document === 'undefined') return
  const reduce = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  document.getElementById('tasksGrid')?.scrollIntoView?.({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
}
