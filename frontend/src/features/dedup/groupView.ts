// features/dedup/groupView.ts —— 重复组的展示模型（卡片 / 抽屉 / 清理预览共用）
// 把后端字段翻译成「人话」：片名 + 年份、存储位置（与片源分开）、版本质量标签、保留项判定。
import { parseQuality, parseTitleYear, type QualityTags } from '@/features/media/quality'
import type { DedupMediaInfo, GroupFile, GroupListItem } from './api'
import { extractMediaHelpFileName } from './utils'

export type StorageKind = '115' | 'strm' | 'local'

export interface StorageLocation {
  kind: StorageKind
  label: string
  hint: string
}

/** 文件存在哪里：115 网盘 / STRM 链接 / NAS 本地。和片源（REMUX、WEB-DL）是两回事。 */
export function storageLocation(f: GroupFile): StorageLocation {
  if (f.data_source === '115') return { kind: '115', label: '115', hint: '115 网盘' }
  if (/\.strm$/i.test(f.path)) return { kind: 'strm', label: 'STRM', hint: 'STRM 链接文件' }
  return { kind: 'local', label: '本地', hint: 'NAS 本地文件' }
}

export function isRecommendedFile(f: GroupFile, recommendedId: string | null | undefined): boolean {
  if (f.is_recommended) return true
  if (recommendedId && f.file_id === recommendedId) return true
  return f.recommend === 'keep'
}

/** 卡片 / 对比表 / 清理预览共用的版本顺序：保留版本在最前，其余按质量分从高到低 */
export function sortVersions(files: GroupFile[], recommendedId: string | null | undefined): GroupFile[] {
  return files
    .map((f, i) => ({ f, i, keep: isRecommendedFile(f, recommendedId) }))
    .sort((a, b) => Number(b.keep) - Number(a.keep) || Number(b.f.quality_score ?? 0) - Number(a.f.quality_score ?? 0) || a.i - b.i)
    .map((x) => x.f)
}

/** 剧集单集标记：优先取 media_id 的 |SxxExx 后缀，其次从标题里找 */
export function episodeMarker(g: Pick<GroupListItem, 'media_id' | 'representative_title'>): string {
  const fromId = String(g.media_id ?? '').match(/\|(S\d{1,3}E\d{1,4})$/i)
  if (fromId) return fromId[1].toUpperCase()
  const fromTitle = String(g.representative_title ?? '').match(/S\d{1,3}[\s._-]*E\d{1,4}/i)
  return fromTitle ? fromTitle[0].replace(/[\s._-]+/g, '').toUpperCase() : ''
}

/** 反查片名 / 海报用的键（store.media 的键）。不用 media_id：「第01集」这类剧集的 media_id 是裸 id，会被同号电影顶掉 */
export function mediaKeyOf(g: Pick<GroupListItem, 'media_lookup_id'>): string {
  return String(g.media_lookup_id ?? '').trim()
}

/** 剧集判定：集号、扫描类型、反查键的 |tv、TMDB 反查结果，任一成立即是剧集 */
export function isTvGroup(g: GroupListItem, media: DedupMediaInfo | undefined): boolean {
  if (episodeMarker(g) || g.media_type === 'tv' || g.media_type === 'series') return true
  return mediaKeyOf(g).endsWith('|tv') || (!!media?.matched && media.kind === 'tv')
}

export interface GroupDisplay {
  title: string
  year: number | null
  poster: string | null
  backdrop: string | null
}

/** 卡片 / 抽屉标题：TMDB 命中用片名 + 年份，未命中从文件名解析；本地海报优先（不走外网） */
export function groupDisplay(g: GroupListItem, media: DedupMediaInfo | undefined): GroupDisplay {
  const local = g.poster_url ? String(g.poster_url) : null
  if (media?.matched && media.title) {
    return { title: media.title, year: media.year, poster: local ?? media.poster_url, backdrop: media.backdrop_url }
  }
  const parsed = parseTitleYear(g.representative_title ?? g.media_title ?? '')
  return { title: parsed.title, year: parsed.year, poster: local, backdrop: null }
}

const KNOWN_SOURCES = new Set(['REMUX', 'BluRay', 'WEB-DL', 'WEBRip', 'HDTV', 'DVDRip'])

/** 版本质量标签：后端给了分辨率 / 编码 / 片源就用后端的（与评分同源），HDR 与音轨从文件名补 */
export function versionTags(f: GroupFile): QualityTags {
  const text = [f.title, extractMediaHelpFileName(f.name), f.name, f.path].filter(Boolean).join(' ')
  const parsed = parseQuality(text)
  const source = f.source && KNOWN_SOURCES.has(String(f.source)) ? String(f.source) : parsed.source
  return {
    res: f.resolution ? String(f.resolution) : parsed.res,
    hdr: f.hdr_type ? String(f.hdr_type) : parsed.hdr,
    codec: f.codec ? String(f.codec) : parsed.codec,
    source,
    audio: f.audio_format ? String(f.audio_format) : parsed.audio,
  }
}
