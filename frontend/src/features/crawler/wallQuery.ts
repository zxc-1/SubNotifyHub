// 海报墙筛选 ↔ URL 查询串：刷新、分享链接、从别的页面后退都能回到同一屏。默认值不进 URL。

export type WallTime = 'all' | '24h' | '7d'
export type WallEmby = 'all' | 'in' | 'out'

export interface WallRouteState {
  query: string
  section: string
  time: WallTime
  emby: WallEmby
  page: number
}

type RawQueryValue = string | null | (string | null)[] | undefined

function first(value: RawQueryValue): string {
  const v = Array.isArray(value) ? value[0] : value
  return typeof v === 'string' ? v : ''
}

export function parseWallRoute(query: Record<string, RawQueryValue>): WallRouteState {
  const time = first(query.time)
  const emby = first(query.emby)
  const pageText = first(query.page)
  const page = /^[1-9]\d{0,8}$/.test(pageText) ? Number(pageText) : 1
  return {
    query: first(query.q),
    section: first(query.section),
    time: time === '24h' || time === '7d' ? time : 'all',
    emby: emby === 'in' || emby === 'out' ? emby : 'all',
    page,
  }
}

export function serializeWallRoute(state: WallRouteState): Record<string, string> {
  const out: Record<string, string> = {}
  const q = state.query.trim()
  if (q) out.q = q
  if (state.section) out.section = state.section
  if (state.time !== 'all') out.time = state.time
  if (state.emby !== 'all') out.emby = state.emby
  if (state.page > 1) out.page = String(state.page)
  return out
}
