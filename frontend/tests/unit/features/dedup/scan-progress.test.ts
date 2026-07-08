import { describe, expect, it } from 'vitest'
import type { ScanStatus } from '@/features/dedup/api'
import { isScanIndeterminate, scanProgress } from '@/features/dedup/utils'

function scan(overrides: Partial<ScanStatus>): ScanStatus {
  return { status: 'running', ...overrides }
}

describe('dedup scan progress helpers', () => {
  it('total 未知时进度保持 0，避免显示误导性的百分比', () => {
    expect(scanProgress(scan({ total: 0, scanned: 42_200 }))).toBe(0)
    expect(scanProgress(scan({ total: undefined, scanned: 42_200 }))).toBe(0)
  })

  it('非终态且 total 未知时使用不确定进度', () => {
    for (const status of ['pending', 'queued', 'running', 'paused']) {
      expect(isScanIndeterminate(scan({ status, total: 0 }))).toBe(true)
    }
  })

  it('终态或 total 已知时不使用不确定进度', () => {
    for (const status of ['completed', 'failed', 'cancelled', 'done', 'error']) {
      expect(isScanIndeterminate(scan({ status, total: 0 }))).toBe(false)
    }
    expect(isScanIndeterminate(scan({ status: 'running', total: 100 }))).toBe(false)
    expect(isScanIndeterminate(null)).toBe(false)
  })
})
