// features/subscriptions/catalogView.ts —— 新建订阅时 TMDB 搜索结果、热门推荐的显示
// 海报优先用后端给的 poster_url（#351：本机海报缓存或 TMDB 原图）；没有时用 TMDB 的相对路径
// poster_path 拼 TMDB 图床地址，只认以 / 开头的路径。
import type { CatalogTitle, SubscriptionRecommendation } from '@/types/media'
import { artworkUrl } from './subscriptionView'

export type Work = Pick<CatalogTitle | SubscriptionRecommendation, 'id' | 'media_type'> &
  Partial<
    Pick<
      CatalogTitle,
      | 'title'
      | 'name'
      | 'original_title'
      | 'original_name'
      | 'release_date'
      | 'first_air_date'
      | 'poster_path'
      | 'poster_url'
      | 'overview'
      | 'vote_average'
    >
  >

const TMDB_IMAGE = 'https://image.tmdb.org/t/p/'

export function workTitle(work: Work): string {
  return (
    work.title?.trim() ||
    work.name?.trim() ||
    work.original_title?.trim() ||
    work.original_name?.trim() ||
    `TMDB ${work.id}`
  )
}

export function workYear(work: Work): string | null {
  const date = work.release_date || work.first_air_date
  return date && /^\d{4}/.test(date) ? date.slice(0, 4) : null
}

export function tmdbImage(
  path: string | null | undefined,
  size: 'w185' | 'w342' | 'w780',
): string | null {
  return path && path.startsWith('/') ? `${TMDB_IMAGE}${size}${path}` : null
}

/** 作品卡片的海报：后端的 poster_url，没有时拼 poster_path，都没有是 null */
export function workPoster(work: Work): string | null {
  return artworkUrl(work.poster_url) ?? tmdbImage(work.poster_path, 'w185')
}
