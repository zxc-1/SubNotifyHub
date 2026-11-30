import { describe, expect, it } from 'vitest'
import { parseWallRoute, serializeWallRoute } from '@/features/crawler/wallQuery'

describe('海报墙筛选 ↔ URL', () => {
  it('默认值不进 URL', () => {
    expect(
      serializeWallRoute({ query: '', section: '', time: 'all', emby: 'all', page: 1 }),
    ).toEqual({})
  })

  it('非默认值写进 URL，去掉搜索词首尾空白', () => {
    expect(
      serializeWallRoute({ query: ' abc ', section: '亚洲有码', time: '7d', emby: 'out', page: 3 }),
    ).toEqual({
      q: 'abc',
      section: '亚洲有码',
      time: '7d',
      emby: 'out',
      page: '3',
    })
  })

  it('读 URL 能还原', () => {
    expect(
      parseWallRoute({ q: 'abc', section: '亚洲有码', time: '24h', emby: 'in', page: '2' }),
    ).toEqual({
      query: 'abc',
      section: '亚洲有码',
      time: '24h',
      emby: 'in',
      page: 2,
    })
  })

  it('空 query 全是默认值，方便判断 URL 里有没有带筛选', () => {
    expect(parseWallRoute({})).toEqual({
      query: '',
      section: '',
      time: 'all',
      emby: 'all',
      page: 1,
    })
  })

  it.each([
    [{ time: 'forever' }, { time: 'all' }],
    [{ emby: 'maybe' }, { emby: 'all' }],
    [{ page: '0' }, { page: 1 }],
    [{ page: '-3' }, { page: 1 }],
    [{ page: 'abc' }, { page: 1 }],
    [{ page: '2.5' }, { page: 1 }],
    [{ page: '1e9' }, { page: 1 }],
  ])('手改的非法值 %o 退回默认', (input, expected) => {
    expect(parseWallRoute(input)).toMatchObject(expected)
  })

  it('重复参数取第一个，null 当空', () => {
    expect(parseWallRoute({ q: ['a', 'b'], section: null })).toMatchObject({
      query: 'a',
      section: '',
    })
  })
})
