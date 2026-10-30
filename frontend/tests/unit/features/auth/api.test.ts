import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchDashboardHomePosters, useAuthApi } from '@/features/auth/api'

function mockFetchOnce(body: unknown, status = 200): void {
  vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response)
}

describe('auth api', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('fetchDashboardHomePosters returns non-empty poster URLs from dashboard home envelope', async () => {
    mockFetchOnce({
      success: true,
      data: { poster_wall_urls: ['/a.jpg', '', 123, '/b.jpg'] },
    })

    await expect(fetchDashboardHomePosters()).resolves.toEqual(['/a.jpg', '/b.jpg'])
    expect(globalThis.fetch).toHaveBeenCalledWith('/admin/api/dashboard/home', {
      method: 'GET',
      headers: { Accept: 'application/json' },
      credentials: 'include',
    })
  })

  it('fetchDashboardHomePosters falls back to empty list for malformed envelopes', async () => {
    mockFetchOnce({ success: true, data: { poster_wall_urls: null } })

    await expect(fetchDashboardHomePosters()).resolves.toEqual([])
  })

  it('登录被限流（429）：带出后端写的要等多久，登录页原样显示', async () => {
    // admin/routes_auth.py：同一 IP 10 分钟内失败 5 次
    mockFetchOnce(
      {
        success: false,
        data: null,
        error: { code: 'LOGIN_RATE_LIMITED', message: '登录失败次数过多，请 10 分钟后再试。' },
      },
      429,
    )

    await expect(useAuthApi().login({ username: 'admin', password: 'x' })).rejects.toMatchObject({
      status: 429,
      message: '登录失败次数过多，请 10 分钟后再试。',
    })
  })
})
