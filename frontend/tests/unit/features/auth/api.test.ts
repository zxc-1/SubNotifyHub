import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchDashboardHomePosters } from '@/features/auth/api'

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
})
