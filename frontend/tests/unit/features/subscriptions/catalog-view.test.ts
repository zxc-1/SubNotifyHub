import { describe, expect, it } from 'vitest'
import { tmdbImage, workTitle, workYear } from '@/features/subscriptions/catalogView'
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
})
