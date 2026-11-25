import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useHotlistApi } from '@/features/hotlist/api'

const post = vi.fn()
vi.mock('@/composables/useApi', () => ({ useApi: () => ({ post }) }))

beforeEach(() => vi.clearAllMocks())

describe('hotlist patch API', () => {
  it('把零版本和 generation 放在请求顶层，保留 patch 原状', async () => {
    const patch = { auto_rules: { min_rating: 9 }, top_n: null }
    await useHotlistApi().patchSubscription(123, 'tv_hot', patch, { expected_version: 0, expected_generation: 'opened' })
    expect(post).toHaveBeenCalledWith('/admin/api/hotlist/patch', { chat_id: 123, list_key: 'tv_hot', patch, expected_version: 0, expected_generation: 'opened' })
  })

  it('旧响应无版本的调用继续保持原请求形状', async () => {
    const patch = { notify_new_items: false }
    await useHotlistApi().patchSubscription(123, 'tv_hot', patch)
    expect(post).toHaveBeenCalledWith('/admin/api/hotlist/patch', { chat_id: 123, list_key: 'tv_hot', patch })
  })
})
