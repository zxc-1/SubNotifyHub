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
 * aspect 是块的目标宽高比：在高度放大 aspect 倍的虚拟格子里排，再压回原高度，
 * 排出来的块约 aspect:1 偏扁宽（块里横排文字时用 2，比正方形更放得下名称）。
 */
export function squarify(items: TreemapItem[], width: number, height: number, aspect = 1): TreemapRect[] {
  if (aspect !== 1 && aspect > 0) {
    return squarify(items, width, height * aspect).map((r) => ({ ...r, y: r.y / aspect, h: r.h / aspect }))
  }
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
 * 内边距 7px、名称 11px / 数量 10px（行高 14 / 13）推出；板块名大多是 4 个汉字（约 44px），
 * 所以至少 62px 宽才写得下：两行放得下 → 「名称 + 数量」；只放得下一行 → 只写名称（不让数量被裁半截）；
 * 再窄就不放（竖排的汉字和字母挤成一串难读），由 fitTreemapCount 把这类块并进「其余」。
 */
export function treemapLabelMode(w: number, h: number): 'full' | 'name' | 'none' {
  if (w >= 62 && h >= 46) return 'full'
  if (w >= 62 && h >= 30) return 'name'
  return 'none'
}

/** 超过 k 块时保留前 k-1 块，其余相加成最后一块（「其余」）；不超过时原样返回。values 由调用方按量降序排好。 */
export function foldTail(values: number[], k: number): number[] {
  if (values.length <= k) return values.slice()
  const head = values.slice(0, Math.max(0, k - 1))
  const rest = values.slice(Math.max(0, k - 1)).reduce((a, v) => a + v, 0)
  return [...head, rest]
}

/** 板块库存 treemap 的目标宽高比：块偏扁宽，横排名称放得下（真实分布在 285×92 的格子里能多放 3 块） */
export const LABEL_ASPECT = 2

/**
 * 在 width×height 的格子里最多放几块：从 max 往下试，取第一个让每块都能横排写下名称的块数
 * （按 aspect 排 squarify 后每块的 treemapLabelMode 都是 full / name）。两块都放不下时退到 2 块
 * （名称靠悬停提示）。values 按量降序；返回值 ≤ values.length。
 */
export function fitTreemapCount(values: number[], width: number, height: number, max: number, aspect = LABEL_ASPECT): number {
  const n = values.filter((v) => v > 0).length
  if (n <= 1) return n
  for (let k = Math.min(max, n); k >= 2; k--) {
    const rects = squarify(
      foldTail(values, k).map((value, i) => ({ key: String(i), value })),
      width,
      height,
      aspect,
    )
    if (rects.every((r) => treemapLabelMode(r.w, r.h) !== 'none')) return k
  }
  return 2
}

export type JobSegState = 'ok' | 'fail' | 'cur' | 'wait'

export interface JobStrip {
  /** each：一个作业一段；blocks：作业太多时按类别画比例块 */
  mode: 'each' | 'blocks'
  segs: Array<{ state: JobSegState; n: number }>
  counts: Record<JobSegState, number>
}

/**
 * 正在抓取的作业条：已完成里先画成功、再画失败，然后是进行中、等待。
 * running 缺省（旧载荷只有「已完成 / 总数」）时，还有没完成的就算 1 个在跑；
 * 失败数夹在已完成数以内，运行数夹在没完成的数以内。作业多于 maxEach 时按类别画比例块。
 */
export function jobStrip(
  p: { done: number; total: number; running?: number; failed?: number },
  maxEach = 40,
): JobStrip {
  const clamp = (v: unknown, hi: number): number => Math.min(hi, Math.max(0, Math.floor(Number(v) || 0)))
  const total = clamp(p.total, Number.MAX_SAFE_INTEGER)
  const done = clamp(p.done, total)
  const left = total - done
  const fail = clamp(p.failed, done)
  const cur = p.running == null ? Math.min(1, left) : clamp(p.running, left)
  const counts: Record<JobSegState, number> = { ok: done - fail, fail, cur, wait: left - cur }
  const order: JobSegState[] = ['ok', 'fail', 'cur', 'wait']
  if (total <= maxEach) {
    return { mode: 'each', segs: order.flatMap((state) => Array.from({ length: counts[state] }, () => ({ state, n: 1 }))), counts }
  }
  return { mode: 'blocks', segs: order.filter((state) => counts[state] > 0).map((state) => ({ state, n: counts[state] })), counts }
}
