/* design/tokens.ts —— 与 tokens.css 同源的 TypeScript 常量
 * Vue 组件/composables 通过此处读取，避免在 JS 里硬编码颜色与 z-index
 */

export interface AccentTheme {
  accent: string
  accent2: string
  name: string
}

export const ACCENT_PALETTE: readonly AccentTheme[] = [
  { accent: '#e85d04', accent2: '#ffba08', name: '沙漠金' },
  { accent: '#f97316', accent2: '#fb923c', name: '爆炸橙' },
  { accent: '#3b82f6', accent2: '#60a5fa', name: '星空蓝' },
  { accent: '#10b981', accent2: '#34d399', name: '阴郁绿' },
  { accent: '#06b6d4', accent2: '#22d3ee', name: '梦境青' },
  { accent: '#8b5cf6', accent2: '#a78bfa', name: '自由紫' },
] as const

export function normalizeAccentIndex(i: number): number {
  const n = (Number(i) || 0) | 0
  return ((n % ACCENT_PALETTE.length) + ACCENT_PALETTE.length) % ACCENT_PALETTE.length
}

export function applyAccentVars(root: HTMLElement, index: number): void {
  const t = ACCENT_PALETTE[normalizeAccentIndex(index)]
  root.style.setProperty('--accent', t.accent)
  // 兼容迁移期样式：旧 CSS 片段用 var(--accent2)（无横线），SPA 也写带横线版以兼容新代码
  root.style.setProperty('--accent2', t.accent2)
  root.style.setProperty('--accent-2', t.accent2)
  root.style.setProperty('--accent-glow', t.accent + '3d')
  root.dataset.accentIndex = String(normalizeAccentIndex(index))
}

export const Z_INDEX = {
  base: 1,
  card: 10,
  rail: 50,
  filterBar: 50,
  filterChipOpen: 60,
  topbar: 100,
  popover: 200,
  dock: 900,
  drawer: 1100,
  modal: 1200,
  cmdPalette: 1300,
  toast: 1500,
  mobileNav: 10200,
} as const

export type Theme = 'dark' | 'light'

export type Skin = 'classic' | 'spark'

export const STORAGE_KEYS = {
  theme: 'snh_theme',
  accent: 'snh_accent',
  skin: 'snh_skin',
} as const
