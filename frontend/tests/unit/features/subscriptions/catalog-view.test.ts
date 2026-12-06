import { describe, expect, it } from 'vitest'
import { tmdbImage, workPoster, workTitle, workYear } from '@/features/subscriptions/catalogView'
import { makeCatalogTitle, makeRecommendation } from '../../../fixtures/media/subscriptions'

describe('TMDB 作品的显示', () => {
  it('名称：电影用 title、剧集用 name，都没有时退回原名，再退回 TMDB 编号', () => {
    expect(workTitle(makeCatalogTitle())).toBe('绝命毒师')
    expect(workTitle(makeRecommendation())).toBe('沙丘')
    expect(workTitle(makeCatalogTitle({ name: null, original_name: 'Breaking Bad' }))).toBe(
      'Breaking Bad',
    )
    expect(workTitle({ id: 7, media_type: 'tv' })).toBe('TMDB 7')
  })

  it('年份取上映或首播日期的年；海报拼 TMDB 图床地址，没有路径就是 null', () => {
    expect(workYear(makeCatalogTitle())).toBe('2008')
    expect(workYear(makeRecommendation())).toBe('2021')
    expect(workYear({ id: 1, media_type: 'movie' })).toBeNull()
    expect(tmdbImage('/abc.jpg', 'w185')).toBe('https://image.tmdb.org/t/p/w185/abc.jpg')
    expect(tmdbImage(null, 'w185')).toBeNull()
    expect(tmdbImage('abc.jpg', 'w342')).toBeNull()
  })

  it('海报优先用后端给的 poster_url（本机海报缓存或 TMDB 原图，#351），没有再拼 poster_path', () => {
    expect(workPoster(makeCatalogTitle({ poster_url: '/poster_cache/tmdb/abc.jpg' }))).toBe(
      '/poster_cache/tmdb/abc.jpg',
    )
    expect(
      workPoster(makeRecommendation({ poster_url: 'https://image.tmdb.org/t/p/original/x.jpg' })),
    ).toBe('https://image.tmdb.org/t/p/original/x.jpg')
    expect(workPoster(makeCatalogTitle({ poster_url: null }))).toBe(
      'https://image.tmdb.org/t/p/w185/ggFHVNu6YYI5L9pCfOacjizRGt.jpg',
    )
    // 认不出的地址不用（不是站内路径也不是 http(s)）
    expect(
      workPoster(makeCatalogTitle({ poster_url: 'javascript:alert(1)', poster_path: null })),
    ).toBeNull()
    expect(
      workPoster(makeCatalogTitle({ poster_url: '//evil.test/x.jpg', poster_path: null })),
    ).toBeNull()
  })
})
