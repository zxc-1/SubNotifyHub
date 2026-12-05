// features/subscriptions/selection.ts —— 订阅的选集范围（selection），规则同后端 subscriptions/selection.py
// - mode=all：全部季（以后出的新季也算），特别篇看 include_specials；季列表为空。
// - mode=explicit：只要列出的季，seasons 不能为空，选了 0（S00）就是带特别篇。
// - episode_ranges 按季号字符串索引，只能给已选的季；起止集含端点，排除集优先；三项全空就不写这一季。

export interface EpisodeRange {
  min_episode: number | null
  max_episode: number | null
  exclude_episodes: number[]
}

export interface Selection {
  mode: 'all' | 'explicit'
  seasons: number[]
  include_specials: boolean
  episode_ranges?: Record<string, EpisodeRange>
}

export const ALL_SEASONS: Selection = Object.freeze({
  mode: 'all',
  seasons: [],
  include_specials: false,
}) as Selection

/** 电影固定这样（后端会把电影的范围改写成这个） */
export const MOVIE_SELECTION: Selection = ALL_SEASONS

/** 从订阅详情里不带结构的 selection 读出来；读不懂的按全部季处理 */
export function readSelection(raw: unknown): Selection {
  if (typeof raw !== 'object' || raw === null) return ALL_SEASONS
  const value = raw as Record<string, unknown>
  const seasons = Array.isArray(value.seasons)
    ? value.seasons.filter((s): s is number => Number.isInteger(s) && s >= 0)
    : []
  const ranges =
    typeof value.episode_ranges === 'object' && value.episode_ranges !== null
      ? (value.episode_ranges as Record<string, EpisodeRange>)
      : undefined
  const selection: Selection =
    value.mode === 'explicit' && seasons.length > 0
      ? { mode: 'explicit', seasons: sortUnique(seasons), include_specials: seasons.includes(0) }
      : { mode: 'all', seasons: [], include_specials: value.include_specials === true }
  return ranges && Object.keys(ranges).length > 0
    ? { ...selection, episode_ranges: ranges }
    : selection
}

export function toggleSeason(selection: Selection, season: number): Selection {
  const current = selection.mode === 'explicit' ? selection.seasons : []
  const seasons = current.includes(season)
    ? current.filter((s) => s !== season)
    : sortUnique([...current, season])
  if (seasons.length === 0) return { mode: 'all', seasons: [], include_specials: false }
  const ranges = pickRanges(selection.episode_ranges, seasons)
  const next: Selection = { mode: 'explicit', seasons, include_specials: seasons.includes(0) }
  return ranges ? { ...next, episode_ranges: ranges } : next
}

export function setEpisodeRange(
  selection: Selection,
  season: number,
  range: EpisodeRange,
): Selection {
  const key = String(season)
  const others = { ...(selection.episode_ranges ?? {}) }
  delete others[key]
  const empty =
    range.min_episode === null && range.max_episode === null && range.exclude_episodes.length === 0
  const ranges = empty
    ? others
    : { ...others, [key]: { ...range, exclude_episodes: sortUnique(range.exclude_episodes) } }
  const { episode_ranges: _drop, ...base } = selection
  return Object.keys(ranges).length > 0 ? { ...base, episode_ranges: ranges } : base
}

/** 排除集的输入：逗号、顿号、空格分开，支持 5-7 区间；不是正整数、区间倒置的算填错 */
export function parseEpisodeList(text: string): number[] | 'invalid' {
  const parts = text
    .split(/[\s,，、]+/)
    .map((p) => p.trim())
    .filter(Boolean)
  const result: number[] = []
  for (const part of parts) {
    const range = /^(\d+)-(\d+)$/.exec(part)
    if (range) {
      const from = Number(range[1])
      const to = Number(range[2])
      if (from < 1 || to < from || to - from > 5000) return 'invalid'
      for (let n = from; n <= to; n += 1) result.push(n)
      continue
    }
    if (!/^\d+$/.test(part) || Number(part) < 1) return 'invalid'
    result.push(Number(part))
  }
  return sortUnique(result)
}

/** 把排除集写回输入框：连续的写成区间 */
export function formatEpisodeList(episodes: readonly number[]): string {
  const sorted = sortUnique([...episodes])
  const parts: string[] = []
  for (let i = 0; i < sorted.length; i += 1) {
    let j = i
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j += 1
    parts.push(j - i >= 2 ? `${sorted[i]}-${sorted[j]}` : sorted.slice(i, j + 1).join(', '))
    i = j
  }
  return parts.join(', ')
}

function pickRanges(
  ranges: Record<string, EpisodeRange> | undefined,
  seasons: readonly number[],
): Record<string, EpisodeRange> | null {
  if (!ranges) return null
  const kept = Object.fromEntries(
    Object.entries(ranges).filter(([key]) => seasons.includes(Number(key))),
  )
  return Object.keys(kept).length > 0 ? kept : null
}

function sortUnique(values: readonly number[]): number[] {
  return [...new Set(values)].sort((a, b) => a - b)
}
