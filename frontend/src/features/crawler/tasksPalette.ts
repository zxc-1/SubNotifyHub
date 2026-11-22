// features/crawler/tasksPalette.ts —— 任务页数据配色
// 来源色固定（不随全站 accent 轮换），保证同一来源在所有图里同色。
// key 兼容 canonical id（sehuatang）与 dashboard by_source 的 UI 别名（sht）。

const SOURCE_COLORS: Readonly<Record<string, string>> = {
  sht: '#ff7a3d',
  sehuatang: '#ff7a3d',
  t66y: '#fbbf24',
  x1080x: '#a78bfa',
}

const FALLBACK_SOURCE_COLOR = '#94a3b8'

export function sourceColor(key: string | null | undefined): string {
  return SOURCE_COLORS[String(key ?? '').trim().toLowerCase()] ?? FALLBACK_SOURCE_COLOR
}

/** 板块 treemap 的暖 → 冷色序（最多 7 个真实板块）；「其余」聚合块用中性灰 */
export const SECTION_PALETTE: readonly string[] = ['#ff7a3d', '#f59e0b', '#ec4899', '#8b5cf6', '#3b82f6', '#10b981', '#06b6d4']
export const SECTION_REST_COLOR = '#475569'

/** 任务状态色：卡片色晕、走势线、状态点共用 */
export const STATE_COLORS = {
  ok: '#34d399',
  running: '#60a5fa',
  fail: '#fb7185',
  off: '#94a3b8',
  pending: '#fbbf24',
} as const
