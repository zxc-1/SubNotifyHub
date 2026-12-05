import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { subscriptionIntents, subscriptionsApi } from '@/features/subscriptions/api'
import { makeSubscription } from '../../../fixtures/media/subscriptions'

function fakeClient() {
  return {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn().mockResolvedValue({ job_id: 'j', state: 'queued', revision: 1 }),
    put: vi.fn(),
    patch: vi.fn().mockResolvedValue({}),
    del: vi.fn().mockResolvedValue({}),
  }
}

const sub = makeSubscription({ subscription_id: 'sub 1', revision: 7 })

describe('订阅接口：读', () => {
  it('列表带筛选和游标，不走缓存；空的筛选项不发', async () => {
    const client = fakeClient()
    const api = subscriptionsApi(client as unknown as ApiClient)
    await api.list({
      title: '毒师',
      lifecycle: 'paused',
      progress: 'incomplete',
      limit: 60,
      cursor: 'c1',
    })
    const [path, params, opts] = client.get.mock.calls[0]
    expect(path).toBe('/api/media/subscriptions')
    expect(params).toEqual({
      title: '毒师',
      lifecycle: 'paused',
      progress: 'incomplete',
      limit: 60,
      cursor: 'c1',
    })
    expect(opts.noCache).toBe(true)
  })

  it('详情、季集、运行记录、自选来源按订阅 ID 读，ID 要转义', async () => {
    const client = fakeClient()
    const api = subscriptionsApi(client as unknown as ApiClient)
    await api.get('sub 1')
    await api.items('sub 1', { season: 0, limit: 200 })
    await api.runs('sub 1', { cursor: null, limit: 20 })
    await api.sources('sub 1')
    expect(client.get.mock.calls.map(([p, q]) => [p, q])).toEqual([
      ['/api/media/subscriptions/sub%201', undefined],
      ['/api/media/subscriptions/sub%201/items', { season: 0, limit: 200 }],
      ['/api/media/subscriptions/sub%201/runs', { cursor: null, limit: 20 }],
      ['/api/media/subscriptions/sub%201/sources', undefined],
    ])
  })

  it('搜索预览按任务 ID 读汇总和候选；作品、热门、默认值、账号、目录、STRM 配置、后缀各走各的接口', async () => {
    const client = fakeClient()
    const api = subscriptionsApi(client as unknown as ApiClient)
    await api.searchSummary('job_1')
    await api.candidates('job_1', { decision: 'rejected', cursor: 'x' })
    await api.catalogSearch({ query: '绝命毒师', media_type: 'tv' })
    await api.catalogTitle('tv', 1396)
    await api.catalogSeason(1396, 0)
    await api.discover('popular-tv', 2)
    await api.defaults()
    await api.cloudAccounts()
    await api.directories({ binding_id: 'b1', parent_id: '0', cursor: null })
    await api.strmProfiles({ limit: 200 })
    await api.videoExtensions()
    await api.batchRunItems('job_batch', 'c2')
    expect(client.get.mock.calls.map(([p, q]) => [p, q])).toEqual([
      ['/api/media/search-results/job_1', undefined],
      ['/api/media/search-results/job_1/candidates', { decision: 'rejected', cursor: 'x' }],
      ['/api/media/catalog/search', { query: '绝命毒师', media_type: 'tv' }],
      ['/api/media/catalog/tv/1396', undefined],
      ['/api/media/catalog/tv/1396', { season: 0 }],
      ['/api/media/subscriptions/discover/popular-tv', { page: 2 }],
      ['/api/media/subscription-defaults', undefined],
      ['/api/media/cloud-accounts', undefined],
      ['/api/media/directories', { binding_id: 'b1', parent_id: '0', cursor: null }],
      ['/api/media/strm-profiles', { limit: 200 }],
      ['/api/media/subscriptions/video-extensions', undefined],
      ['/api/media/subscriptions/batch-runs/job_batch/items', { cursor: 'c2', limit: 50 }],
    ])
  })
})

describe('订阅接口：写', () => {
  it('新建带完整请求体；保存只带改动和订阅自己的版本号', () => {
    const create = subscriptionIntents.createIntent(
      { media_type: 'tv', tmdb_id: 1396, title: 'Breaking Bad', run_immediately: true },
      '绝命毒师',
    )
    expect(create).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions',
      body: { media_type: 'tv', tmdb_id: 1396, title: 'Breaking Bad', run_immediately: true },
      description: '新建订阅：绝命毒师',
      sensitive: false,
      state: 'idle',
    })
    const patch = subscriptionIntents.patchIntent(sub, { policy: { quality: null } }, '绝命毒师')
    expect(patch).toMatchObject({
      method: 'PATCH',
      path: '/api/media/subscriptions/sub%201',
      body: { expected_revision: 7, policy: { quality: null } },
      description: '保存订阅：绝命毒师',
    })
  })

  it('运行、暂停、恢复、搜索预览带版本号；归档是 DELETE，版本号放查询参数、不带请求体', () => {
    const t = '绝命毒师'
    const expected = { expected_revision: 7 }
    expect(subscriptionIntents.runIntent(sub, t)).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/sub%201/run',
      body: expected,
      description: '立即运行：绝命毒师',
    })
    expect(subscriptionIntents.pauseIntent(sub, t)).toMatchObject({
      path: '/api/media/subscriptions/sub%201/pause',
      body: expected,
      description: '暂停订阅：绝命毒师',
    })
    expect(subscriptionIntents.resumeIntent(sub, t)).toMatchObject({
      path: '/api/media/subscriptions/sub%201/resume',
      body: expected,
      description: '恢复订阅：绝命毒师',
    })
    expect(subscriptionIntents.searchIntent(sub, t)).toMatchObject({
      path: '/api/media/subscriptions/sub%201/search',
      body: expected,
      description: '搜索预览：绝命毒师',
    })
    const archive = subscriptionIntents.archiveIntent(sub, t)
    expect(archive).toMatchObject({
      method: 'DELETE',
      path: '/api/media/subscriptions/sub%201?expected_revision=7',
      description: '归档订阅：绝命毒师',
    })
    expect(archive.body).toBeUndefined()
  })

  it('批量操作每项带自己的版本号；运行全部只发范围', () => {
    const other = makeSubscription({ subscription_id: 'sub_2', revision: 2 })
    expect(subscriptionIntents.batchIntent('pause', [sub, other])).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/batch-pause',
      body: {
        items: [
          { subscription_id: 'sub 1', expected_revision: 7 },
          { subscription_id: 'sub_2', expected_revision: 2 },
        ],
      },
      description: '批量暂停 2 个订阅',
    })
    expect(subscriptionIntents.batchIntent('archive', [sub]).description).toBe('批量归档 1 个订阅')
    expect(subscriptionIntents.batchRunIntent()).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/batch-runs',
      body: { scope: 'all_active' },
      description: '运行全部启用的订阅',
    })
  })

  it('重找：剧集带季和集的范围，电影只带版本号', () => {
    const scope = { seasons: [1, 2], episodes: { '1': 'all' as const, '2': [1, 3] } }
    expect(subscriptionIntents.refetchIntent(sub, scope, '绝命毒师')).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/sub%201/refetch',
      body: { expected_revision: 7, seasons_episodes: scope },
      description: '重找：绝命毒师',
    })
    expect(subscriptionIntents.refetchIntent(sub, null, '沙丘').body).toEqual({
      expected_revision: 7,
    })
  })

  it('自选来源：带链接或密码的请求标成敏感（刷新后不落盘请求体）；版本号用订阅的', () => {
    const add = subscriptionIntents.addSourceIntent(
      sub,
      { url: 'https://115cdn.com/s/abc', password: 'x1y2' },
      '绝命毒师',
    )
    expect(add).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/sub%201/sources',
      body: { expected_revision: 7, url: 'https://115cdn.com/s/abc', password: 'x1y2' },
      sensitive: true,
      description: '添加自选链接：绝命毒师',
    })
    const toggle = subscriptionIntents.patchSourceIntent(
      sub,
      'src 1',
      { enabled: false },
      '绝命毒师',
    )
    expect(toggle).toMatchObject({
      method: 'PATCH',
      path: '/api/media/subscriptions/sub%201/sources/src%201',
      body: { expected_revision: 7, enabled: false },
      sensitive: false,
    })
    expect(
      subscriptionIntents.patchSourceIntent(
        sub,
        'src 1',
        { url: 'magnet:?xt=urn:btih:abc' },
        '绝命毒师',
      ).sensitive,
    ).toBe(true)
    const remove = subscriptionIntents.deleteSourceIntent(sub, 'src 1', '绝命毒师')
    expect(remove).toMatchObject({
      method: 'DELETE',
      path: '/api/media/subscriptions/sub%201/sources/src%201?expected_revision=7',
    })
    expect(remove.body).toBeUndefined()
    expect(subscriptionIntents.revalidateSourceIntent(sub, 'src 1', '绝命毒师')).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/sub%201/sources/src%201/revalidate',
      body: { expected_revision: 7 },
    })
  })

  it('归档清理：先预览（带要不要删云文件、STRM），确认时带预览 ID 和摘要', () => {
    expect(
      subscriptionIntents.cleanupPreviewIntent(sub, { cloud: true, strm: false }, '绝命毒师'),
    ).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/sub%201/cleanup/previews',
      body: { expected_revision: 7, cloud: true, strm: false },
    })
    expect(
      subscriptionIntents.cleanupConfirmIntent(
        sub,
        { preview_id: 'p1', digest: 'd'.repeat(64) },
        '绝命毒师',
      ),
    ).toMatchObject({
      method: 'POST',
      path: '/api/media/subscriptions/sub%201/cleanup/confirm',
      body: { preview_id: 'p1', digest: 'd'.repeat(64) },
      description: '归档并清理：绝命毒师',
    })
  })

  it('send 带幂等键发出', async () => {
    const client = fakeClient()
    const api = subscriptionsApi(client as unknown as ApiClient)
    const intent = api.runIntent(sub, '绝命毒师')
    await api.send(intent)
    const [path, body, opts] = client.post.mock.calls[0]
    expect(path).toBe('/api/media/subscriptions/sub%201/run')
    expect(body).toEqual({ expected_revision: 7 })
    expect(opts.headers['Idempotency-Key']).toBe(intent.key)
  })
})
