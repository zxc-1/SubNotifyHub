// tests/unit/features/crawler/tasks-viz.test.ts —— 任务页可视化几何（纯函数）
// 覆盖：treemap 面积守恒与不重叠、仪表盘弧长、24 小时节律钟的方位与长度、迷你走势、离群封顶、刻度取整。

import { describe, expect, it } from 'vitest'
import {
  bucketDateLabel,
  clockBars,
  localRhythm,
  niceMax,
  ringDash,
  robustCap,
  sparkPoints,
  squarify,
  treemapLabelMode,
} from '@/features/crawler/tasksViz'

function overlap(a: { x: number; y: number; w: number; h: number }, b: typeof a): number {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
  const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
  return w > 0 && h > 0 ? w * h : 0
}

describe('squarify', () => {
  const items = [
    { key: 'a', value: 147 },
    { key: 'b', value: 82 },
    { key: 'c', value: 58 },
    { key: 'd', value: 49 },
    { key: 'e', value: 20 },
    { key: 'f', value: 18 },
    { key: 'rest', value: 50 },
  ]

  it('每个块面积与数值成正比，总面积等于容器面积', () => {
    const rects = squarify(items, 194, 100)
    expect(rects).toHaveLength(items.length)
    const total = items.reduce((a, it) => a + it.value, 0)
    let area = 0
    for (const r of rects) {
      area += r.w * r.h
      const src = items.find((it) => it.key === r.key)!
      expect((r.w * r.h) / (194 * 100)).toBeCloseTo(src.value / total, 6)
    }
    expect(area).toBeCloseTo(194 * 100, 4)
  })

  it('块都在容器内且互不重叠', () => {
    const rects = squarify(items, 194, 100)
    for (const r of rects) {
      expect(r.x).toBeGreaterThanOrEqual(-1e-9)
      expect(r.y).toBeGreaterThanOrEqual(-1e-9)
      expect(r.x + r.w).toBeLessThanOrEqual(194 + 1e-6)
      expect(r.y + r.h).toBeLessThanOrEqual(100 + 1e-6)
    }
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) expect(overlap(rects[i], rects[j])).toBeLessThan(1e-6)
    }
  })

  it('保持调用方给定的顺序（「其余」由调用方排在最后）', () => {
    expect(squarify(items, 194, 100).map((r) => r.key)).toEqual(items.map((it) => it.key))
  })

  it('空输入或全为 0 时返回空数组', () => {
    expect(squarify([], 100, 100)).toEqual([])
    expect(squarify([{ key: 'z', value: 0 }], 100, 100)).toEqual([])
  })
})

describe('ringDash', () => {
  it('弧长按百分比取周长的比例', () => {
    const { length, circumference } = ringDash(25, 10)
    expect(circumference).toBeCloseTo(2 * Math.PI * 10, 6)
    expect(length).toBeCloseTo(circumference / 4, 6)
  })

  it('百分比夹紧到 0–100，非法值按 0', () => {
    expect(ringDash(150, 10).length).toBeCloseTo(2 * Math.PI * 10, 6)
    expect(ringDash(-5, 10).length).toBe(0)
    expect(ringDash(Number.NaN, 10).length).toBe(0)
  })
})

describe('clockBars', () => {
  const opts = { cx: 74, r0: 34, rMax: 62, minLen: 6 }

  it('始终 24 根（不足补 0，超出截断）', () => {
    expect(clockBars([1, 2, 3], opts)).toHaveLength(24)
    expect(clockBars(Array.from({ length: 30 }, () => 1), opts)).toHaveLength(24)
  })

  it('0 点朝正上方，6 点朝正右方（顺时针）', () => {
    const bars = clockBars(Array.from({ length: 24 }, () => 5), opts)
    expect(bars[0].x1).toBeCloseTo(opts.cx, 6)
    expect(bars[0].x2).toBeCloseTo(opts.cx, 6)
    expect(bars[0].y2).toBeLessThan(bars[0].y1)
    expect(bars[6].y1).toBeCloseTo(opts.cx, 6)
    expect(bars[6].x2).toBeGreaterThan(bars[6].x1)
  })

  it('最大值那根顶到 rMax，比例为 1；全 0 时都是最短长度', () => {
    const vals = Array.from({ length: 24 }, (_, h) => (h === 21 ? 40 : 10))
    const peak = clockBars(vals, opts)[21]
    expect(peak.ratio).toBe(1)
    expect(Math.hypot(peak.x2 - opts.cx, peak.y2 - opts.cx)).toBeCloseTo(opts.rMax, 6)
    const flat = clockBars(Array.from({ length: 24 }, () => 0), opts)
    for (const b of flat) {
      expect(b.ratio).toBe(0)
      expect(Math.hypot(b.x2 - b.x1, b.y2 - b.y1)).toBeCloseTo(opts.minLen, 6)
    }
  })
})

describe('sparkPoints', () => {
  it('x 从 0 铺到 width；最大值贴顶，0 贴底', () => {
    const pts = sparkPoints([0, 5, 10], 100, 40, { pad: 3 })
    expect(pts[0][0]).toBe(0)
    expect(pts[2][0]).toBe(100)
    expect(pts[2][1]).toBeCloseTo(3, 6)
    expect(pts[0][1]).toBeCloseTo(37, 6)
  })

  it('全 0 时是一条贴底的平线', () => {
    for (const [, y] of sparkPoints([0, 0, 0, 0], 100, 40, { pad: 3 })) expect(y).toBeCloseTo(37, 6)
  })

  it('fromMin 模式以最小值为底，放大起伏', () => {
    const pts = sparkPoints([100, 150, 200], 100, 40, { pad: 3, fromMin: true })
    expect(pts[0][1]).toBeCloseTo(37, 6)
    expect(pts[2][1]).toBeCloseTo(3, 6)
  })

  it('空数组返回空；单点画成平线', () => {
    expect(sparkPoints([], 100, 40)).toEqual([])
    expect(sparkPoints([7], 100, 40)).toHaveLength(2)
  })
})

describe('robustCap（离群回填峰封顶，沿用旧 AreaChart 规则）', () => {
  it('分布平稳时不封顶', () => {
    expect(robustCap([150, 160, 170, 155, 165, 158, 162])).toBeUndefined()
  })

  it('存在一次性回填巨峰时，按 p92 加 10% 取整封顶', () => {
    const vals = [150, 160, 170, 155, 165, 158, 162, 168, 152, 159, 161, 157, 9000]
    const cap = robustCap(vals)!
    expect(cap).toBeGreaterThan(170)
    expect(cap).toBeLessThan(400)
    expect(cap % 10).toBe(0)
  })

  it('有效点少于 4 个不封顶', () => {
    expect(robustCap([1, 2, 9000])).toBeUndefined()
  })
})

describe('niceMax（坐标轴上限取整）', () => {
  it('取不小于原值的整齐刻度', () => {
    expect(niceMax(257)).toBe(300)
    expect(niceMax(193)).toBe(200)
    expect(niceMax(8)).toBe(8)
    expect(niceMax(1234)).toBe(1500)
  })

  it('0 或负数给出默认刻度', () => {
    expect(niceMax(0)).toBe(10)
    expect(niceMax(-3)).toBe(10)
  })
})

describe('localRhythm（后端节律按 UTC 小时分桶，转成本地小时）', () => {
  it('东八区：UTC 13 点的量落在本地 21 点', () => {
    const utc = Array.from({ length: 24 }, (_, h) => (h === 13 ? 40 : 1))
    const local = localRhythm(utc, -480)
    expect(local).toHaveLength(24)
    expect(local[21]).toBe(40)
    expect(local[13]).toBe(1)
  })

  it('西五区：UTC 2 点落在本地 21 点；UTC 时区原样返回', () => {
    const utc = Array.from({ length: 24 }, (_, h) => (h === 2 ? 9 : 0))
    expect(localRhythm(utc, 300)[21]).toBe(9)
    expect(localRhythm(utc, 0)).toEqual(utc)
  })

  it('半小时时区按整点向下取（UTC+5:30 → 偏 5 小时）', () => {
    const utc = Array.from({ length: 24 }, (_, h) => (h === 0 ? 7 : 0))
    expect(localRhythm(utc, -330)[5]).toBe(7)
  })

  it('不足 24 个补 0，非法值按 0', () => {
    expect(localRhythm([], -480)).toEqual(Array.from({ length: 24 }, () => 0))
    expect(localRhythm([Number.NaN, -3], 0).slice(0, 2)).toEqual([0, 0])
  })
})

describe('bucketDateLabel（daily 桶日期 → 轴标签）', () => {
  it('ISO 日期显示为 月/日，不受本地时区影响', () => {
    expect(bucketDateLabel('2026-10-05')).toBe('10/5')
    expect(bucketDateLabel('2026-01-31')).toBe('1/31')
  })

  it('空串或非法值返回空', () => {
    expect(bucketDateLabel('')).toBe('')
    expect(bucketDateLabel('not-a-date')).toBe('')
  })
})

describe('treemapLabelMode（treemap 块里放得下哪种标签）', () => {
  it('够宽够高：横排名称 + 数量', () => {
    expect(treemapLabelMode(80, 60)).toBe('full')
    expect(treemapLabelMode(52, 46)).toBe('full')
  })

  it('够宽但只放得下一行：只写名称，不让数量被裁掉半截（真实库存里「中文字幕」块约 40px 高）', () => {
    expect(treemapLabelMode(120, 40)).toBe('name')
    expect(treemapLabelMode(52, 34)).toBe('name')
  })

  it('窄而高：竖排名称（真实库存里第三大的板块就是这种块）', () => {
    expect(treemapLabelMode(42, 86)).toBe('v')
    expect(treemapLabelMode(51, 120)).toBe('v')
  })

  it('又窄又矮：不放标签，靠悬停提示', () => {
    expect(treemapLabelMode(26, 46)).toBe('none')
    expect(treemapLabelMode(60, 20)).toBe('none')
    expect(treemapLabelMode(18, 200)).toBe('none')
  })
})
