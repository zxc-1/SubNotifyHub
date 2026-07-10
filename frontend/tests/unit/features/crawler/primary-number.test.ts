// tests/unit/features/crawler/primary-number.test.ts —— 海报卡番号 chip 收敛纯函数
// number 字段可能是逗号双写法（DASS-914, DASS-00914）或过量前导零（x1080x 五位补零）。
// primaryNumber 取首个番号并做前导零归一（保底三位），镜像后端 numbering._normalize_digits，
// 让卡片 chip 只显示一个干净主番号；无番号回退空串。

import { describe, expect, it } from 'vitest'
import { primaryNumber } from '@/features/crawler/utils'

describe('primaryNumber', () => {
  it('takes the first alias from a comma-joined dual number', () => {
    expect(primaryNumber('DASS-914, DASS-00914')).toBe('DASS-914')
  })

  it('strips over-padded leading zeros but keeps three-digit minimum', () => {
    expect(primaryNumber('DASS-00914')).toBe('DASS-914')
    expect(primaryNumber('DASS-00001')).toBe('DASS-001')
    expect(primaryNumber('SSIS-001')).toBe('SSIS-001')
  })

  it('unifies zero-padded and canonical forms to the same value', () => {
    expect(primaryNumber('DASS-00914')).toBe(primaryNumber('DASS-914'))
  })

  it('splits on full-width and other separators', () => {
    expect(primaryNumber('DASS-914，DASS-00914')).toBe('DASS-914')
    expect(primaryNumber('DASS-914 / DASS-00914')).toBe('DASS-914')
  })

  it('leaves FC2 long ids untouched', () => {
    expect(primaryNumber('FC2-PPV-4886228')).toBe('FC2-PPV-4886228')
  })

  it('returns a non-code value unchanged (best-effort passthrough)', () => {
    expect(primaryNumber('无番号')).toBe('无番号')
  })

  it('returns empty string for empty / nullish input', () => {
    expect(primaryNumber('')).toBe('')
    expect(primaryNumber(undefined)).toBe('')
    expect(primaryNumber(null)).toBe('')
  })
})
