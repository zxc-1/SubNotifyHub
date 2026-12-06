import { describe, expect, it } from 'vitest'

const { router } = await import('@/router')

describe('订阅的路由', () => {
  it('列表和详情各有一页，都算媒体组', () => {
    const list = router.resolve('/admin/subscriptions')
    expect(list.name).toBe('subscriptions')
    expect(list.meta).toMatchObject({ title: '订阅', group: 'media' })
    const detail = router.resolve('/admin/subscriptions/sub_1')
    expect(detail.name).toBe('subscription-detail')
    expect(detail.params.id).toBe('sub_1')
    expect(detail.meta).toMatchObject({ title: '订阅详情', group: 'media' })
  })

  it('设置是单独一页，不会被当成 ID 叫 settings 的订阅详情', () => {
    const settings = router.resolve('/admin/subscriptions/settings')
    expect(settings.name).toBe('subscription-settings')
    expect(settings.meta).toMatchObject({ title: '订阅设置', group: 'media' })
  })

  it('TMDB 智能目录也是单独一页', () => {
    const page = router.resolve('/admin/subscriptions/smart-dirs')
    expect(page.name).toBe('subscription-smart-dirs')
    expect(page.meta).toMatchObject({ title: 'TMDB 智能目录', group: 'media' })
  })
})

describe('STRM 的路由', () => {
  it('四个子页各有一页，都算媒体组', () => {
    expect(
      [
        '/admin/strm',
        '/admin/strm/artifacts',
        '/admin/strm/share-playback',
        '/admin/strm/settings',
      ].map((path) => {
        const r = router.resolve(path)
        return [r.name, r.meta.title, r.meta.group]
      }),
    ).toEqual([
      ['strm', 'STRM', 'media'],
      ['strm-artifacts', 'STRM 产物', 'media'],
      ['strm-share-playback', '分享播放', 'media'],
      ['strm-settings', 'STRM 设置', 'media'],
    ])
  })
})
