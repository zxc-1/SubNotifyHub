import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

import {
  RAPID_CARD_GAP,
  RAPID_CARD_HEIGHT,
  RAPID_CARD_HEIGHT_NARROW,
  RAPID_CARD_NARROW_QUERY,
} from '@/features/rapid/utils'

// 虚拟列表按固定行高定位卡片，行高来自 utils 常量，真实卡高来自 rapid.css 的 --rapid-card-h。
// 两者一旦漂移，每行都会累积偏移（卡片重叠或留空隙）。这里把 CSS 与常量钉在一起。
const css = readFileSync(join(process.cwd(), 'src/features/rapid/rapid.css'), 'utf-8')

function declaredCardHeights(source: string): number[] {
  return [...source.matchAll(/--rapid-card-h:\s*(\d+)px/g)].map((m) => Number(m[1]))
}

describe('rapid 任务卡行高单一真源', () => {
  it('CSS 只在桌面与窄屏两处声明卡高', () => {
    expect(declaredCardHeights(css)).toHaveLength(2)
  })

  it('桌面/窄屏卡高与虚拟列表常量一致', () => {
    const [desktop, narrow] = declaredCardHeights(css)

    expect(desktop).toBe(RAPID_CARD_HEIGHT)
    expect(narrow).toBe(RAPID_CARD_HEIGHT_NARROW)
  })

  it('列表 gap 与虚拟列表 itemGap 一致', () => {
    // 列表间距同样走 token，token 值必须等于虚拟列表的 itemGap
    expect(css).toMatch(/\.rapid-task-list-virtual-inner\s*\{[^}]*gap:\s*var\(--rapid-card-gap\)/s)
    expect(css).toMatch(new RegExp(`--rapid-card-gap:\\s*${RAPID_CARD_GAP}px`))
  })

  it('窄屏卡高的断点与页面挑选 itemHeight 用的媒体查询一致', () => {
    const breakpoint = RAPID_CARD_NARROW_QUERY.match(/(\d+)px/)?.[1]
    expect(breakpoint).toBeTruthy()
    // 窄屏卡高必须声明在同一个断点的 media block 内
    const narrowBlock = css.slice(css.indexOf(`@media (max-width: ${breakpoint}px)`))
    expect(narrowBlock).toContain(`--rapid-card-h: ${RAPID_CARD_HEIGHT_NARROW}px`)
  })

  it('卡片高度锁死，内容形态不改变行高', () => {
    expect(css).toMatch(/\.rapid-task-card\s*\{[^}]*height:\s*var\(--rapid-card-h\)/s)
    // 状态槽在固定卡高内伸缩，且溢出被裁掉——进度条/错误/结果三种形态都撑不高卡片
    expect(css).toMatch(/\.rapid-task-slot\s*\{[^}]*overflow:\s*hidden/s)
  })
})
