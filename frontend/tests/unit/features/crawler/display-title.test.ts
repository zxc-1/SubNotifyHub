// tests/unit/features/crawler/display-title.test.ts —— 海报卡标题清洗纯函数
// 卡片已独立展示 number/source chip，标题开头的 `番号 [BT](来源)(番号)` 属冗余噪声，
// displayTitle 只剥离开头连续的标记块，遇到真实正文即停，绝不误删正文里的括号。

import { describe, expect, it } from 'vitest'
import { displayTitle } from '@/features/crawler/utils'

describe('displayTitle', () => {
  it('strips leading number + [BT] + (source) + (number) noise block', () => {
    expect(
      displayTitle('FC2-PPV-4886228 [BT](FC2)【清楚】色白美人OLとガチハメ', 'FC2-PPV-4886228'),
    ).toBe('【清楚】色白美人OLとガチハメ')
  })

  it('strips repeated number in parentheses but keeps real body', () => {
    expect(
      displayTitle('420STH-122 [BT](MGS)(420STH-122) AKAI(22)【素人ホイホイ】', '420STH-122'),
    ).toBe('AKAI(22)【素人ホイホイ】')
  })

  it('keeps parentheses that belong to the real title body', () => {
    expect(displayTitle('SIRO-5646 [BT](MGS)(SIRO-5646) ダイヤモンド級の体', 'SIRO-5646')).toBe(
      'ダイヤモンド級の体',
    )
  })

  it('detects leading number by pattern when number field is absent', () => {
    expect(displayTitle('336KNB-409 [BT](MGS)(336KNB-409)【旦那はもはや】')).toBe(
      '【旦那はもはや】',
    )
  })

  it('returns trimmed title unchanged when there is no noise prefix', () => {
    expect(displayTitle('  普通のタイトル  ', undefined)).toBe('普通のタイトル')
  })

  it('falls back to the raw title when stripping would leave it empty', () => {
    expect(displayTitle('FC2-PPV-4886228 [BT](FC2)', 'FC2-PPV-4886228')).toBe(
      'FC2-PPV-4886228 [BT](FC2)',
    )
  })

  it('handles empty / missing title safely', () => {
    expect(displayTitle('', 'FC2-PPV-1')).toBe('')
    expect(displayTitle(undefined as unknown as string)).toBe('')
  })
})
