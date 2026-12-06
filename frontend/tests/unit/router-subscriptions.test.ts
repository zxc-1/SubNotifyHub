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
})
