import { describe, expect, it } from 'vitest'
import {
  SOURCE_IDS,
  DEFAULT_DB_SOURCE,
  SOURCE_FILTER_OPTIONS,
  canonicalizeSource,
  sourceLabel,
  formatSources,
} from '@/features/crawler/sourceMap'

describe('crawler source mapping', () => {
  describe('canonicalizeSource', () => {
    it('把旧 UI alias sht 归一到 canonical sehuatang', () => {
      expect(canonicalizeSource('sht')).toBe('sehuatang')
      expect(canonicalizeSource('SHT')).toBe('sehuatang')
    })

    it('把 x1080 / 1080x alias 归一到 x1080x', () => {
      expect(canonicalizeSource('x1080')).toBe('x1080x')
      expect(canonicalizeSource('1080x')).toBe('x1080x')
      expect(canonicalizeSource('X1080X')).toBe('x1080x')
    })

    it('canonical id 原样返回（去空白 + 小写）', () => {
      expect(canonicalizeSource(' sehuatang ')).toBe('sehuatang')
      expect(canonicalizeSource('t66y')).toBe('t66y')
    })

    it('未知 source 归一为小写去空白后原样返回', () => {
      expect(canonicalizeSource('Unknown')).toBe('unknown')
    })

    it('空值返回空串', () => {
      expect(canonicalizeSource('')).toBe('')
      expect(canonicalizeSource(undefined)).toBe('')
      expect(canonicalizeSource(null)).toBe('')
    })
  })

  describe('sourceLabel', () => {
    it('canonical id 映射到用户可见 label', () => {
      expect(sourceLabel('sehuatang')).toBe('SHT')
      expect(sourceLabel('x1080x')).toBe('X1080X')
      expect(sourceLabel('t66y')).toBe('T66Y')
    })

    it('先 canonical 再取 label，兼容旧 alias 输入', () => {
      expect(sourceLabel('sht')).toBe('SHT')
      expect(sourceLabel('1080x')).toBe('X1080X')
    })

    it('未知 source 回退为原始值本身', () => {
      expect(sourceLabel('other')).toBe('other')
    })
  })

  describe('formatSources', () => {
    it('把 {source: count} 映射为 label 并按 label 展示', () => {
      expect(formatSources({ sehuatang: 5, x1080x: 2 })).toBe('SHT 5 · X1080X 2')
    })

    it('对旧 alias key 也走 canonical label', () => {
      expect(formatSources({ sht: 3 })).toBe('SHT 3')
    })

    it('空对象返回空串', () => {
      expect(formatSources({})).toBe('')
    })
  })

  describe('filter options', () => {
    it('SOURCE_IDS 为 canonical id 集合', () => {
      expect(SOURCE_IDS).toEqual(['sehuatang', 'x1080x', 't66y'])
    })

    it('筛选项 value 使用 canonical id（SHT 项 value 是 sehuatang，能命中 source=sehuatang）', () => {
      const sht = SOURCE_FILTER_OPTIONS.find((o) => o.label === 'SHT')
      expect(sht?.value).toBe('sehuatang')
    })

    it('包含「全部」空 value 选项在首位', () => {
      expect(SOURCE_FILTER_OPTIONS[0].value).toBe('')
    })
  })

  describe('默认 DB source 锁定为 canonical', () => {
    it('DEFAULT_DB_SOURCE 为 canonical sehuatang', () => {
      expect(DEFAULT_DB_SOURCE).toBe('sehuatang')
    })
  })
})
