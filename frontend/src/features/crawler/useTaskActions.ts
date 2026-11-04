// features/crawler/useTaskActions.ts —— 任务卡片墙与「正在抓取」共用的运行 / 启停动作（含结果提示）

import { useToast } from '@/composables/useToast'
import { useCrawlerStore } from './store'
import type { Task } from './api'

export function useTaskActions() {
  const store = useCrawlerStore()
  const toast = useToast()

  async function runTask(task: Pick<Task, 'id' | 'name'>): Promise<void> {
    toast.info(`▶ 任务「${task.name}」已开始`)
    const r = await store.runTask(task.id)
    if (r.busy) toast.info(`「${task.name}」的定时抓取还在进行，这次不会重复抓，跑完后任务卡会自动更新`)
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
