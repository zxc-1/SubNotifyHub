import { describe, it, expect, vi } from 'vitest'
import {
  formatNumber,
  formatRelativeTime,
  formatDateTime,
  formatBytes,
} from '@/utils/format'

describe('formatNumber', () => {
  it('returns dash for nullish or non-finite', () => {
    expect(formatNumber(null)).toBe('—')
    expect(formatNumber(undefined)).toBe('—')
    expect(formatNumber('')).toBe('—')
    expect(formatNumber(Number.NaN)).toBe('—')
  })

  it('formats numbers with zh-CN grouping', () => {
    expect(formatNumber(1234567)).toBe('1,234,567')
    expect(formatNumber('1000')).toBe('1,000')
  })
})

describe('formatRelativeTime', () => {
  it('returns 从未 for empty', () => {
    expect(formatRelativeTime(null)).toBe('从未')
    expect(formatRelativeTime(undefined)).toBe('从未')
    expect(formatRelativeTime(0)).toBe('从未')
  })

  it('uses 刚刚 for <60s', () => {
    const now = 1_700_000_000_000
    vi.spyOn(Date, 'now').mockReturnValue(now)
    expect(formatRelativeTime(now - 30_000)).toBe('刚刚')
    expect(formatRelativeTime(now + 5_000)).toBe('刚刚')
    vi.restoreAllMocks()
  })

  it('uses 分钟前 / 小时前 / 天前 in steps', () => {
    const now = 1_700_000_000_000
    vi.spyOn(Date, 'now').mockReturnValue(now)
    expect(formatRelativeTime(now - 5 * 60_000)).toBe('5 分钟前')
    expect(formatRelativeTime(now - 3 * 3_600_000)).toBe('3 小时前')
    expect(formatRelativeTime(now - 4 * 86_400_000)).toBe('4 天前')
    vi.restoreAllMocks()
  })
})

describe('formatDateTime', () => {
  it('returns dash for empty', () => {
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime(undefined)).toBe('—')
    expect(formatDateTime('')).toBe('—')
  })

  it('formats various input shapes', () => {
    expect(formatDateTime(new Date(0))).toMatch(/1970/)
    expect(formatDateTime('2026-05-24T10:00:00Z')).toMatch(/2026/)
  })

  it('returns dash for invalid date', () => {
    expect(formatDateTime('not-a-date')).toBe('—')
  })
})

describe('formatBytes', () => {
  it('handles edge cases', () => {
    expect(formatBytes(null)).toBe('—')
    expect(formatBytes(undefined)).toBe('—')
    expect(formatBytes(0)).toBe('0 B')
  })

  it('scales to unit', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.00 KB')
    expect(formatBytes(1.5 * 1024 * 1024)).toBe('1.50 MB')
  })
})
