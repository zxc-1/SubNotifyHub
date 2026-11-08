// 未保存变更计数：只数真正会改变后端判断的差异。
// 开关关掉时表单删键（setDirtyField(undefined)），而旧数据里可能存着与缺省等价的显式值：
// block_unrated: false（缺省放行）、strict_meta: true（缺省拦截，douban_hotlist/rules.py _meta_rule_is_strict）。
// 打开再关掉不该在浮条上留下「1 项未保存」。

import { describe, expect, it } from 'vitest'
import { countRulesDiff } from '@/features/hotlist/utils'

describe('countRulesDiff', () => {
  it('与缺省等价的显式值不算差异', () => {
    expect(countRulesDiff({ block_unrated: false }, {})).toBe(0)
    expect(countRulesDiff({ strict_meta: true }, {})).toBe(0)
    expect(countRulesDiff({ min_rating: 7, block_unrated: false, strict_meta: true }, { min_rating: 7 })).toBe(0)
  })

  it('真正改变判断的值照常计数', () => {
    expect(countRulesDiff({ block_unrated: true }, {})).toBe(1)
    expect(countRulesDiff({ strict_meta: false }, {})).toBe(1)
    expect(countRulesDiff({ min_rating: 7 }, { min_rating: 8 })).toBe(1)
    expect(countRulesDiff({}, { min_rating: 8, kw_white: ['特别篇'] })).toBe(2)
  })

  it('关键词只比集合，不比顺序', () => {
    expect(countRulesDiff({ kw_black: ['花絮', '预告'] }, { kw_black: ['预告', '花絮'] })).toBe(0)
    expect(countRulesDiff({ kw_black: ['花絮'] }, { kw_black: ['花絮', '预告'] })).toBe(1)
  })
})
