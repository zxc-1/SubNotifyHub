// features/crawler/tasksViz.ts —— 任务页可视化的纯几何计算
// treemap / 环形进度 / 24 小时节律钟 / 迷你走势 / 坐标取整。不碰 DOM，组件只负责渲染。

export interface TreemapItem {
  key: string
  value: number
}

export interface TreemapRect extends TreemapItem {
  x: number
  y: number
  w: number
  h: number
}

/**
 * Squarified treemap（Bruls 等）：按调用方给定顺序把块依次铺进剩余矩形的短边，
 * 加入下一块会让本行最差长宽比变差时收行。面积与数值严格成正比；
 * 顺序由调用方决定（例如「其余」聚合块固定放最后）。
 */
export function squarify(items: TreemapItem[], width: number, height: number): TreemapRect[] {
  const valid = items.filter((it) => it.value > 0)
  const total = valid.reduce((a, it) => a + it.value, 0)
  if (!valid.length || total <= 0 || width <= 0 || height <= 0) return []
  const scale = (width * height) / total
  const out: TreemapRect[] = []
  let x = 0
  let y = 0
  let w = width
  let h = height
  let row: TreemapItem[] = []

  const worst = (r: TreemapItem[], side: number): number => {
    const s = r.reduce((a, it) => a + it.value * scale, 0)
    let max = 0
    for (const it of r) {
      const a = it.value * scale
      max = Math.max(max, (side * side * a) / (s * s), (s * s) / (side * side * a))
    }
    return max
  }

  const flush = (): void => {
    const s = row.reduce((a, it) => a + it.value * scale, 0)
    if (w >= h) {
      const cw = s / h
      let cy = y
      for (const it of row) {
        const ch = (it.value * scale) / cw
        out.push({ ...it, x, y: cy, w: cw, h: ch })
        cy += ch
      }
      x += cw
      w -= cw
    } else {
      const ch = s / w
      let cx = x
      for (const it of row) {
        const cw = (it.value * scale) / ch
        out.push({ ...it, x: cx, y, w: cw, h: ch })
        cx += cw
      }
      y += ch
      h -= ch
    }
    row = []
  }

  for (const it of valid) {
    const side = Math.min(w, h)
    if (row.length && worst([...row, it], side) > worst(row, side)) flush()
    row.push(it)
  }
  if (row.length) flush()
  return out
}

/** 环形进度的弧长：百分比夹紧到 0–100，非数字按 0。 */
export function ringDash(pct: number, r: number): { length: number; circumference: number } {
  const circumference = 2 * Math.PI * r
  const p = Number.isFinite(pct) ? Math.min(100, Math.max(0, pct)) : 0
  return { length: (p / 100) * circumference, circumference }
}

export interface ClockBar {
  hour: number
  value: number
  ratio: number
  x1: number
  y1: number
  x2: number
  y2: number
}

export interface ClockOptions {
  cx: number
  r0: number
  rMax: number
  minLen: number
}

/** 24 小时径向节律钟：0 点朝正上方顺时针排布；长度按最大值归一，全 0 时都取最短长度。 */
export function clockBars(values: number[], opts: ClockOptions): ClockBar[] {
  const vals = Array.from({ length: 24 }, (_, h) => Math.max(0, Number(values[h]) || 0))
  const max = Math.max(...vals)
  return vals.map((value, hour) => {
    const ratio = max > 0 ? value / max : 0
    const a = (hour / 24) * Math.PI * 2 - Math.PI / 2
    const len = opts.minLen + ratio * (opts.rMax - opts.r0 - opts.minLen)
    const cos = Math.cos(a)
    const sin = Math.sin(a)
    return {
      hour,
      value,
      ratio,
      x1: opts.cx + opts.r0 * cos,
      y1: opts.cx + opts.r0 * sin,
      x2: opts.cx + (opts.r0 + len) * cos,
      y2: opts.cx + (opts.r0 + len) * sin,
    }
  })
}

export interface SparkOptions {
  pad?: number
  /** 以最小值为底（放大起伏）；默认以 0 为底（看绝对量） */
  fromMin?: boolean
}

/** 迷你走势坐标：x 均匀铺满 width；单点画成平线；全 0 时贴底。 */
export function sparkPoints(
  values: number[],
  width: number,
  height: number,
  opts: SparkOptions = {},
): Array<[number, number]> {
  const pad = opts.pad ?? 0
  const vals = values.map((v) => Math.max(0, Number(v) || 0))
  if (!vals.length) return []
  const series = vals.length === 1 ? [vals[0], vals[0]] : vals
  const max = Math.max(...series)
  const min = opts.fromMin ? Math.min(...series) : 0
  const span = max - min
  const inner = height - pad * 2
  return series.map((v, i) => {
    const t = span > 0 ? (v - min) / span : 0
    return [(i / (series.length - 1)) * width, height - pad - t * inner]
  })
}

/**
 * 离群回填峰封顶（沿用旧 AreaChart 的规则）：取正值的 p92，峰值 ≥ 1.5×p92 时
 * 按 p92×1.1 向上取整到 10 封顶；有效点少于 4 个或分布平稳时返回 undefined（不裁剪）。
 */
export function robustCap(values: number[]): number | undefined {
  const pos = values.filter((v) => v > 0).sort((a, b) => a - b)
  if (pos.length < 4) return undefined
  const peak = pos[pos.length - 1]
  const p92 = pos[Math.min(pos.length - 1, Math.floor(pos.length * 0.92))]
  if (peak < p92 * 1.5) return undefined
  const capped = Math.ceil((p92 * 1.1) / 10) * 10
  return capped > 0 ? capped : undefined
}

const NICE_STEPS = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]

/** 坐标轴上限取整：不小于原值的 {1,1.5,2,2.5,3,4,5,6,8,10}×10^n；非正数返回 10。 */
export function niceMax(v: number): number {
  if (!(v > 0)) return 10
  const base = 10 ** Math.floor(Math.log10(v))
  for (const m of NICE_STEPS) {
    if (m * base >= v) return Math.round(m * base * 1000) / 1000
  }
  return 10 * base
}

/**
 * 节律钟的小时桶转成本地小时：后端按 strftime('%H', created_at) 分桶，created_at 由 SQLite
 * CURRENT_TIMESTAMP 写入，是 UTC。tzOffsetMinutes 传 Date#getTimezoneOffset()（东八区为 -480）。
 * 非整点时区把桶归到桶起点所在的本地小时。
 */
export function localRhythm(utcValues: number[], tzOffsetMinutes: number): number[] {
  const shift = Math.floor(-tzOffsetMinutes / 60)
  const out = Array.from({ length: 24 }, () => 0)
  for (let h = 0; h < 24; h++) {
    const v = Number(utcValues[h])
    out[(((h + shift) % 24) + 24) % 24] = Number.isFinite(v) && v > 0 ? v : 0
  }
  return out
}

/** daily 桶的 ISO 日期（YYYY-MM-DD）→「月/日」；按字面解析，不经 Date，避免时区把日期挪一天。 */
export function bucketDateLabel(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso ?? ''))
  if (!m) return ''
  const month = Number(m[2])
  const day = Number(m[3])
  if (month < 1 || month > 12 || day < 1 || day > 31) return ''
  return `${month}/${day}`
}

/**
 * treemap 块里放哪种标签（入参是块的像素宽高，含 4px 间隙前的尺寸）。阈值按 LibraryTile 的
 * 内边距 7px、名称 11px / 数量 10px（行高 14 / 13）推出：
 * 两行放得下 → 「名称 + 数量」；只放得下一行 → 只写名称（不让数量被裁半截）；
 * 窄而高 → 竖排名称（至少两个字）；其余不放，靠悬停提示。
 */
export function treemapLabelMode(w: number, h: number): 'full' | 'name' | 'v' | 'none' {
  if (w >= 52 && h >= 46) return 'full'
  if (w >= 52 && h >= 30) return 'name'
  if (w >= 24 && h >= 64) return 'v'
  return 'none'
}
