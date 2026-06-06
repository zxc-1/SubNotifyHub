// dedup templates API 契约测试
// 锁定 setActive 与后端 services/dedup/api/templates.py 的契约：
//   PUT /admin/api/dedup/templates/active，name 在 body。
// 回归保护：曾误用 POST /templates/{name}/activate（后端不存在该端点 → 404/405）。

import { describe, it, expect, vi, beforeEach } from 'vitest'

const getSpy = vi.fn()
const postSpy = vi.fn()
const putSpy = vi.fn()
const delSpy = vi.fn()

vi.mock('@/composables/useApi', () => ({
  useApi: () => ({ get: getSpy, post: postSpy, put: putSpy, del: delSpy }),
}))

// 在 mock 之后导入被测模块
import { useDedupApi } from '@/features/dedup/api'

describe('dedup templates.setActive 前后端契约', () => {
  beforeEach(() => {
    getSpy.mockReset()
    postSpy.mockReset()
    putSpy.mockReset()
    delSpy.mockReset()
  })

  it('发 PUT /admin/api/dedup/templates/active 且 name 在 body，不走 POST', async () => {
    putSpy.mockResolvedValue({
      success: true,
      data: { name: 'pro', display_name: '专业模板', message: '已切换' },
    })

    const api = useDedupApi()
    const r = await api.templates.setActive('pro')

    expect(putSpy).toHaveBeenCalledWith('/admin/api/dedup/templates/active', { name: 'pro' })
    expect(postSpy).not.toHaveBeenCalled()
    expect(r.display_name).toBe('专业模板')
    expect(r.message).toBe('已切换')
  })
})
