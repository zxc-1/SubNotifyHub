// features/crawler/utils.ts —— 纯函数：时间/频率/状态/分页

import type { Poster, Task, TaskFreq, TaskHealth } from './api'

export function fmtFreq(freq: TaskFreq | undefined): string {
  if (!freq || freq === 'manual') return '仅手动'
  if (freq === 'hourly') return '每小时'
  if (freq === 'daily') return '每天'
  if (freq === 'weekly') return '每周'
  if (freq === '6h') return '6 小时'
  if (freq === '12h') return '12 小时'
  return String(freq)
}

const FREQ_MS: Record<string, number> = {
  hourly: 3600 * 1000,
  '6h': 6 * 3600 * 1000,
  '12h': 12 * 3600 * 1000,
  daily: 86_400 * 1000,
  weekly: 7 * 86_400 * 1000,
}

export function nextRunStr(freq: TaskFreq | undefined): string {
  if (!freq || freq === 'manual') return '仅手动'
  const ms = FREQ_MS[String(freq)]
  if (!ms) return '—'
  const next = Date.now() + ms
  return formatTime(next)
}

export function formatTime(ts: number | string | null | undefined): string {
  if (!ts) return '—'
  const t = typeof ts === 'string' ? Date.parse(ts) : Number(ts)
  if (!Number.isFinite(t)) return '—'
  const ms = t < 1e12 ? t * 1000 : t
  const diff = Date.now() - ms
  if (diff < 0) {
    return shortDateTime(ms)
  }
  const sec = Math.floor(diff / 1000)
  if (sec < 60) return `${sec} 秒前`
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min} 分钟前`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  if (d < 7) return `${d} 天前`
  return shortDateTime(ms)
}

function shortDateTime(ms: number): string {
  const d = new Date(ms)
  const pad = (n: number): string => (n < 10 ? `0${n}` : `${n}`)
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function taskStatus(task: Task): TaskHealth {
  return String(task.healthStatus || task.runStatus || '').toLowerCase() as TaskHealth
}

export function taskBucket(task: Task): 'ok' | 'warn' | 'err' | 'idle' {
  const s = taskStatus(task)
  const hasShared = Boolean(task.healthStatus || task.runStatus)
  if (!task.enabled || s === 'idle') return 'idle'
  if (s === 'failed') return 'err'
  if (s === 'running') return 'warn'
  if (['success', 'ready'].includes(s) || (!hasShared && task.lastOk)) return 'ok'
  return 'idle'
}

export function statusLabel(bucket: 'ok' | 'warn' | 'err' | 'idle'): string {
  if (bucket === 'ok') return '运行'
  if (bucket === 'warn') return '运行中'
  if (bucket === 'err') return '失败'
  return '暂停'
}

export function healthScore(task: Task): number | null {
  const bucket = taskBucket(task)
  if (bucket === 'idle') return null
  if (bucket === 'warn') return 60
  return task.lastOk ? Math.min(100, 80 + (task.lastCount ?? 0)) : 0
}

export function canDeliver(p: Poster): boolean {
  return p.status === 'new' || p.status === 'failed'
}

export function deliverLabel(p: Poster): string {
  if (p.status === 'delivered') return '已投递'
  if (p.status === 'queued') return '投递中'
  if (p.status === 'failed') return '重投'
  return '一键投递'
}

/** 简单分页器：返回当前页的页号数组（含 '…' 占位符） */
export function paginate(current: number, total: number): Array<number | '…'> {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const pages: Array<number | '…'> = [1]
  if (current > 4) pages.push('…')
  const lo = Math.max(2, current - 1)
  const hi = Math.min(total - 1, current + 1)
  for (let i = lo; i <= hi; i++) pages.push(i)
  if (current < total - 3) pages.push('…')
  pages.push(total)
  return pages
}
