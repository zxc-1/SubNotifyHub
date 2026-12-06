// features/subscriptions/episodeMatrix.ts —— 订阅详情的季 × 集矩阵（设计 6.2）
// 季集记录来自 /subscriptions/{id}/items：选集范围里的集都有记录（已播的 wanted / verified / unknown，没播的 waiting）。
// 有记录或选了的季各画一行；集数取记录里最大的集号和 TMDB 季列表的集数里大的那个，没记录的格子按选集范围
// 算缺失或不在范围。TMDB 里有、但没选也没记录的季不画格子，只在下面写一句。
import type { CatalogSeasonSummary, SubscriptionItemView } from '@/types/media'
import { CELL_STATES, cellLabel, cellState, inSelection, type CellState } from './subscriptionView'

export interface MatrixCell {
  season: number
  episode: number
  state: CellState
  label: string
  item: SubscriptionItemView | null
}

export interface MatrixRow {
  season: number
  name: string
  cells: MatrixCell[]
  /** 这一季已保存的集（有核验过的文件） */
  saved: number
  /** 这一季要的集：选了且已经播出（同后端进度的 wanted），还没播出和不在范围的不算 */
  wanted: number
}

const SAVED: ReadonlySet<CellState> = new Set(['strm', 'saved', 'strm_failed'])
const NOT_WANTED: ReadonlySet<CellState> = new Set(['waiting', 'excluded'])

type SelectionLike = Parameters<typeof inSelection>[0]

export function seasonName(season: number, catalog: CatalogSeasonSummary[] = []): string {
  const known = catalog.find((s) => s.season_number === season)?.name?.trim()
  if (known) return known
  return season === 0 ? '特别篇' : `第 ${season} 季`
}

function selectedSeasons(selection: SelectionLike): number[] {
  if (selection.mode !== 'explicit' || !Array.isArray(selection.seasons)) return []
  return selection.seasons.filter((s): s is number => Number.isInteger(s))
}

export function buildMatrix(
  items: readonly SubscriptionItemView[],
  selection: SelectionLike,
  catalog: CatalogSeasonSummary[] = [],
): MatrixRow[] {
  const bySeason = new Map<number, Map<number, SubscriptionItemView>>()
  for (const item of items) {
    const row = bySeason.get(item.season) ?? new Map<number, SubscriptionItemView>()
    row.set(item.episode, item)
    bySeason.set(item.season, row)
  }
  const seasons = [...new Set([...bySeason.keys(), ...selectedSeasons(selection)])].sort(
    (a, b) => a - b,
  )
  const rows = seasons.map((season) => {
    const recorded = bySeason.get(season) ?? new Map<number, SubscriptionItemView>()
    const known = catalog.find((s) => s.season_number === season)?.episode_count ?? 0
    const last = Math.max(known, ...recorded.keys(), 0)
    const cells: MatrixCell[] = []
    for (let episode = 1; episode <= last; episode += 1) {
      const item = recorded.get(episode) ?? null
      const view = cellState(item ?? undefined, inSelection(selection, season, episode))
      cells.push({ season, episode, ...view, item })
    }
    return {
      season,
      name: seasonName(season, catalog),
      cells,
      saved: cells.filter((c) => SAVED.has(c.state)).length,
      wanted: cells.filter((c) => !NOT_WANTED.has(c.state)).length,
    }
  })
  // 选了、但既没有记录也不知道有几集的季（例如还没读到 TMDB）不画空行
  return rows.filter((row) => row.cells.length > 0)
}

/** TMDB 里有、但没画出来的季（没选、也没记录） */
export function otherSeasons(rows: MatrixRow[], catalog: CatalogSeasonSummary[]): string[] {
  const drawn = new Set(rows.map((r) => r.season))
  return catalog
    .filter((s): s is CatalogSeasonSummary & { season_number: number } =>
      Number.isInteger(s.season_number),
    )
    .filter((s) => !drawn.has(s.season_number))
    .sort((a, b) => a.season_number - b.season_number)
    .map((s) => seasonName(s.season_number, catalog))
}

export function matrixCounts(
  rows: MatrixRow[],
): Array<{ state: CellState; label: string; count: number }> {
  const counts = new Map<CellState, number>()
  for (const row of rows) {
    for (const cell of row.cells) counts.set(cell.state, (counts.get(cell.state) ?? 0) + 1)
  }
  return CELL_STATES.filter((state) => counts.has(state)).map((state) => ({
    state,
    label: cellLabel(state),
    count: counts.get(state) ?? 0,
  }))
}
