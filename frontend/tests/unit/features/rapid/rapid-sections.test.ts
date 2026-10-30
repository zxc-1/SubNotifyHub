import { describe, expect, it } from 'vitest'
import { matchesFilter, sectionOf, sectionQueries, tabCountsFrom } from '@/features/rapid/utils'

// 后端 TaskStatus 全量 18 态（services/netdisk_rapid/models.py）
const ALL_STATUSES = [
  'pending',
  'detecting',
  'probing_native',
  'receiving',
  'resolving_openlist',
  'preflighting',
  'hashing',
  'rapiding',
  'uploading',
  'moving',
  'cancel_requested',
  'awaiting_confirmation',
  'success',
  'failed',
  'skipped',
  'cancelled',
  'cleaning',
  'cleaned',
]

describe('秒传任务分区', () => {
  it('每个状态只归一个区：进行中 / 需要处理 / 最近完成', () => {
    expect(ALL_STATUSES.filter((s) => sectionOf(s) === 'attention')).toEqual(['awaiting_confirmation', 'failed'])
    expect(ALL_STATUSES.filter((s) => sectionOf(s) === 'done')).toEqual(['success', 'skipped', 'cancelled', 'cleaned'])
    expect(ALL_STATUSES.filter((s) => sectionOf(s) === 'active')).toEqual([
      'pending',
      'detecting',
      'probing_native',
      'receiving',
      'resolving_openlist',
      'preflighting',
      'hashing',
      'rapiding',
      'uploading',
      'moving',
      'cancel_requested',
      'cleaning',
    ])
  })

  it('「全部」三区各取各的；三区状态合起来正好是全量、互不重叠', () => {
    const queries = sectionQueries('all')
    expect(queries.map((q) => q.key)).toEqual(['active', 'attention', 'done'])
    const statuses = queries.flatMap((q) => [...q.statuses])
    expect(new Set(statuses).size).toBe(statuses.length)
    expect([...statuses].sort()).toEqual([...ALL_STATUSES].sort())
    for (const q of queries) expect(q.statuses.every((s) => sectionOf(s) === q.key)).toBe(true)
  })

  it('单个筛选只取对应区，并收窄到筛选的状态', () => {
    expect(sectionQueries('running').map((q) => [q.key, [...q.statuses].sort()])).toEqual([
      ['active', sectionQueries('all')[0].statuses.slice().sort()],
    ])
    expect(sectionQueries('waiting').map((q) => [q.key, q.statuses])).toEqual([['attention', ['awaiting_confirmation']]])
    expect(sectionQueries('failed').map((q) => [q.key, q.statuses])).toEqual([['attention', ['failed']]])
    expect(sectionQueries('success').map((q) => [q.key, q.statuses])).toEqual([['done', ['success', 'cleaned']]])
  })

  it('tab 计数互斥：进行中不含待确认，已入库含已清理', () => {
    const counts = { success: 4, cleaned: 1, failed: 3, uploading: 1, hashing: 1, pending: 2, awaiting_confirmation: 1, cancelled: 2 }
    expect(tabCountsFrom(counts)).toEqual({ all: 15, running: 4, waiting: 1, failed: 3, success: 5 })
  })

  it('筛选口径与计数一致', () => {
    expect(matchesFilter('pending', 'running')).toBe(true)
    expect(matchesFilter('awaiting_confirmation', 'running')).toBe(false)
    expect(matchesFilter('awaiting_confirmation', 'waiting')).toBe(true)
    expect(matchesFilter('cleaned', 'success')).toBe(true)
    expect(matchesFilter('skipped', 'success')).toBe(false)
  })
})
