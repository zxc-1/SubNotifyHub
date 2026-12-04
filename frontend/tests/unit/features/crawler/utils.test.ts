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
  ageShort,
  posterPill,
  deliverTargetName,
  deliverCtaLabel,
  taskState,
  parseJobProgress,
  formatElapsed,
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

// ---- 重设计：海报卡 / 详情 / 任务卡用到的纯函数 ----

describe('ageShort（卡片紧凑相对时间）', () => {
  const now = new Date(2026, 9, 26, 12, 0, 0).getTime()

  it('无效或空时间返回空串，不显示「—」占位', () => {
    expect(ageShort(null, now)).toBe('')
    expect(ageShort(undefined, now)).toBe('')
    expect(ageShort('', now)).toBe('')
    expect(ageShort('not a date', now)).toBe('')
  })

  it('一分钟内（含时钟漂移导致的未来时间）显示「刚刚」', () => {
    expect(ageShort(now - 20_000, now)).toBe('刚刚')
    expect(ageShort(now + 90_000, now)).toBe('刚刚')
  })

  it('按分钟 / 小时 / 天分档，不带「前」字以免挤掉番号', () => {
    expect(ageShort(now - 5 * 60_000, now)).toBe('5 分钟')
    expect(ageShort(now - 3 * 3_600_000, now)).toBe('3 小时')
    expect(ageShort(now - 2 * 86_400_000, now)).toBe('2 天')
  })

  it('一周以上：同年显示 MM-DD，跨年显示 YYYY-MM', () => {
    expect(ageShort(new Date(2026, 4, 11, 8).getTime(), now)).toBe('05-11')
    expect(ageShort(new Date(2024, 4, 11, 8).getTime(), now)).toBe('2024-05')
  })

  it('兼容秒级时间戳与 ISO 字符串', () => {
    expect(ageShort(Math.floor((now - 3 * 3_600_000) / 1000), now)).toBe('3 小时')
    expect(ageShort(new Date(now - 2 * 86_400_000).toISOString(), now)).toBe('2 天')
  })
})

describe('posterPill（一张卡最多一个角标）', () => {
  it('新条目是默认态，不打标', () => {
    expect(posterPill({ status: 'new', emby: false })).toBeNull()
    expect(posterPill({ status: undefined, emby: false })).toBeNull()
  })

  it('已入库优先于任何投递状态', () => {
    expect(posterPill({ status: 'failed', emby: true })).toBe('lib')
    expect(posterPill({ status: 'queued', emby: true })).toBe('lib')
  })

  it('未入库时按投递状态标注', () => {
    expect(posterPill({ status: 'queued', emby: false })).toBe('queued')
    expect(posterPill({ status: 'failed', emby: false })).toBe('failed')
    expect(posterPill({ status: 'delivered', emby: false })).toBe('delivered')
  })
})

describe('deliverTargetName / deliverCtaLabel（详情主按钮写明投递目标）', () => {
  it('把 settings 的 target 映射成展示名，未知值返回空串', () => {
    expect(deliverTargetName('115')).toBe('115')
    expect(deliverTargetName('cd2')).toBe('CloudDrive2')
    expect(deliverTargetName('CD2')).toBe('CloudDrive2')
    expect(deliverTargetName(undefined)).toBe('')
    expect(deliverTargetName('ftp')).toBe('')
  })

  it('可投递时写明目标；目标未知时退回通用文案', () => {
    expect(deliverCtaLabel({ status: 'new' }, '115')).toBe('投递到 115')
    expect(deliverCtaLabel({ status: 'new' }, '')).toBe('投递')
    expect(deliverCtaLabel({ status: 'failed' }, 'CloudDrive2')).toBe('重新投递到 CloudDrive2')
    expect(deliverCtaLabel({ status: 'failed' }, '')).toBe('重新投递')
  })

  it('已投递 / 投递中显示当前状态，不再暗示可以再点', () => {
    expect(deliverCtaLabel({ status: 'delivered' }, '115')).toBe('已投递')
    expect(deliverCtaLabel({ status: 'queued' }, '115')).toBe('投递中')
  })
})

describe('taskState（任务卡状态，对齐 run_view_service 语义）', () => {
  it('未启用一律为 off', () => {
    expect(taskState(makeTask({ enabled: false, healthStatus: 'failed' }))).toBe('off')
  })

  it('运行中 / 失败 / 成功', () => {
    expect(taskState(makeTask({ healthStatus: 'running' }))).toBe('running')
    expect(taskState(makeTask({ healthStatus: 'failed' }))).toBe('fail')
    expect(taskState(makeTask({ healthStatus: 'success' }))).toBe('ok')
  })

  it('启用但从未运行（runStatus=never）是 pending，不能误标成暂停', () => {
    expect(taskState(makeTask({ healthStatus: 'ready', runStatus: 'never' }))).toBe('pending')
  })

  it('ready 且已运行过视为正常', () => {
    expect(
      taskState(makeTask({ healthStatus: 'ready', runStatus: 'ready', lastRun: 1, lastOk: true })),
    ).toBe('ok')
  })
})

describe('formatElapsed（正在抓取的已运行时长）', () => {
  it('不到 1 分钟写「刚开始」，1 小时内写分钟，再长写小时和分（整点省掉分）', () => {
    expect(formatElapsed(0)).toBe('刚开始')
    expect(formatElapsed(59_000)).toBe('刚开始')
    expect(formatElapsed(60_000)).toBe('1 分钟')
    expect(formatElapsed(12 * 60_000 + 30_000)).toBe('12 分钟')
    expect(formatElapsed(75 * 60_000)).toBe('1 小时 15 分')
    expect(formatElapsed(120 * 60_000)).toBe('2 小时')
  })

  it('负数（服务器与浏览器时钟有偏差）和非数字都按「刚开始」', () => {
    expect(formatElapsed(-5_000)).toBe('刚开始')
    expect(formatElapsed(Number.NaN)).toBe('刚开始')
  })
})

describe('parseJobProgress（live_run.progress_text 是「已完成作业 / 总作业」）', () => {
  it('解析 done / total', () => {
    expect(parseJobProgress('2 / 3')).toEqual({ done: 2, total: 3 })
    expect(parseJobProgress('12/40')).toEqual({ done: 12, total: 40 })
  })

  it('done 超过 total 时夹紧', () => {
    expect(parseJobProgress('5 / 3')).toEqual({ done: 3, total: 3 })
  })

  it('空串、无法解析或 total 为 0 返回 null', () => {
    expect(parseJobProgress('')).toBeNull()
    expect(parseJobProgress(undefined)).toBeNull()
    expect(parseJobProgress('进行中')).toBeNull()
    expect(parseJobProgress('0 / 0')).toBeNull()
  })
})
