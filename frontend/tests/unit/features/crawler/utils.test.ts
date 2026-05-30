import { describe, it, expect } from 'vitest'
import {
  fmtFreq,
  formatTime,
  taskBucket,
  statusLabel,
  healthScore,
  canDeliver,
  deliverLabel,
  paginate,
} from '@/features/crawler/utils'
import type { Poster, Task } from '@/features/crawler/api'

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 't1',
    name: 'demo',
    enabled: true,
    freq: 'daily',
    sources: ['douban'],
    keywords: ['movie'],
    pageLimit: 1,
    runStatus: 'success',
    healthStatus: 'success',
    lastRunAt: null,
    lastOk: 1,
    lastCount: 5,
    ...overrides,
  } as Task
}

describe('fmtFreq', () => {
  it('maps known frequencies', () => {
    expect(fmtFreq('hourly')).toBe('每小时')
    expect(fmtFreq('daily')).toBe('每天')
    expect(fmtFreq('weekly')).toBe('每周')
    expect(fmtFreq('6h')).toBe('6 小时')
    expect(fmtFreq('12h')).toBe('12 小时')
  })
  it('manual + undefined → 仅手动', () => {
    expect(fmtFreq('manual')).toBe('仅手动')
    expect(fmtFreq(undefined)).toBe('仅手动')
  })
})

describe('formatTime', () => {
  it('returns dash for empty/invalid', () => {
    expect(formatTime(null)).toBe('—')
    expect(formatTime(undefined)).toBe('—')
    expect(formatTime('')).toBe('—')
    expect(formatTime('not a date')).toBe('—')
  })

  it('uses 秒前 / 分钟前 / 小时前', () => {
    const now = Date.now()
    expect(formatTime(now - 30_000)).toMatch(/秒前/)
    expect(formatTime(now - 5 * 60_000)).toBe('5 分钟前')
    expect(formatTime(now - 5 * 3_600_000)).toBe('5 小时前')
  })
})

describe('taskBucket', () => {
  it('idle when disabled', () => {
    expect(taskBucket(makeTask({ enabled: false }))).toBe('idle')
  })
  it('err on failed', () => {
    expect(taskBucket(makeTask({ healthStatus: 'failed' }))).toBe('err')
  })
  it('warn on running', () => {
    expect(taskBucket(makeTask({ healthStatus: 'running' }))).toBe('warn')
  })
  it('ok on success', () => {
    expect(taskBucket(makeTask({ healthStatus: 'success' }))).toBe('ok')
  })
})

describe('statusLabel', () => {
  it('maps bucket → label', () => {
    expect(statusLabel('ok')).toBe('运行')
    expect(statusLabel('warn')).toBe('运行中')
    expect(statusLabel('err')).toBe('失败')
    expect(statusLabel('idle')).toBe('暂停')
  })
})

describe('healthScore', () => {
  it('null for idle', () => {
    expect(healthScore(makeTask({ enabled: false }))).toBeNull()
  })
  it('60 for warn (running)', () => {
    expect(healthScore(makeTask({ healthStatus: 'running' }))).toBe(60)
  })
  it('scales by lastCount when ok', () => {
    expect(healthScore(makeTask({ lastCount: 10 }))).toBe(90)
    expect(healthScore(makeTask({ lastCount: 30 }))).toBe(100) // capped
  })
})

describe('canDeliver / deliverLabel', () => {
  function poster(status: Poster['status']): Poster {
    return { id: 'p', title: 't', status, source: 'x' } as Poster
  }

  it('canDeliver only when new/failed', () => {
    expect(canDeliver(poster('new'))).toBe(true)
    expect(canDeliver(poster('failed'))).toBe(true)
    expect(canDeliver(poster('delivered'))).toBe(false)
    expect(canDeliver(poster('queued'))).toBe(false)
  })

  it('deliverLabel reflects status', () => {
    expect(deliverLabel(poster('delivered'))).toBe('已投递')
    expect(deliverLabel(poster('queued'))).toBe('投递中')
    expect(deliverLabel(poster('failed'))).toBe('重投')
    expect(deliverLabel(poster('new'))).toBe('一键投递')
  })
})

describe('paginate', () => {
  it('lists all pages when <=7', () => {
    expect(paginate(1, 1)).toEqual([1])
    expect(paginate(3, 5)).toEqual([1, 2, 3, 4, 5])
    expect(paginate(4, 7)).toEqual([1, 2, 3, 4, 5, 6, 7])
  })

  it('elides middle pages when >7', () => {
    const p = paginate(1, 20)
    expect(p[0]).toBe(1)
    expect(p.includes('…')).toBe(true)
    expect(p[p.length - 1]).toBe(20)
  })

  it('keeps current page in window', () => {
    const p = paginate(10, 20)
    expect(p.includes(10)).toBe(true)
  })
})
