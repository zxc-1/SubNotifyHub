import type { Page, Route } from '@playwright/test'
import type { CatalogTitle, SubscriptionItemView, SubscriptionView } from '../../src/types/media'
import {
  makeCatalogSeason,
  makeCatalogTitle,
  makeCloudAccount,
  makeDefaults,
  makeDirEntry,
  makeStrmProfile,
  makeSubscription,
} from '../fixtures/media/subscriptions'
import type { RecordedWrite } from './media-helpers'

// 原生订阅接口的 e2e 假后端：在 mockNativeMedia 之后调用（后注册的路由先匹配），
// 只接订阅页用到的接口（订阅、默认设置、网盘账号和目录、STRM 配置、TMDB），
// 其余（能力表、事件流、任务）交还给 mockNativeMedia。
// 写请求都记下来（带幂等键）；默认按后端的规矩处理：版本号对不上回 409 REVISION_CONFLICT。
// reply 钩子返回非空时按它回，用来模拟「已有同一部作品」这类回复。

export interface MockReply {
  status: number
  data: unknown
}

export interface SubscriptionsMock {
  subs: Map<string, SubscriptionView>
  items: Map<string, SubscriptionItemView[]>
  catalog: CatalogTitle[]
  writes: RecordedWrite[]
  reply?: (write: RecordedWrite, mock: SubscriptionsMock) => MockReply | undefined
}

const OWNED =
  /^\/(subscriptions|subscription-defaults|cloud-accounts|directories|strm-profiles|catalog)(\/|$)/

const notFound = (message: string): MockReply => ({
  status: 404,
  data: { code: 'NOT_FOUND', message },
})

export async function mockSubscriptions(
  page: Page,
  init: {
    subs?: SubscriptionView[]
    items?: Record<string, SubscriptionItemView[]>
    catalog?: CatalogTitle[]
  } = {},
): Promise<SubscriptionsMock> {
  const mock: SubscriptionsMock = {
    subs: new Map((init.subs ?? []).map((sub) => [sub.subscription_id, sub])),
    items: new Map(Object.entries(init.items ?? {})),
    catalog: init.catalog ?? [makeCatalogTitle()],
    writes: [],
  }

  const send = (route: Route, { status, data }: MockReply) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(
        status < 400 ? { success: true, data } : { success: false, error: data },
      ),
    })

  // TMDB 海报和背景图不出网：按加载失败处理，页面显示占位
  await page.route('https://image.tmdb.org/**', (route) => route.abort('failed'))

  await page.route('**/api/media/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/api\/media/, '')
    if (!OWNED.test(path)) return route.fallback()
    const method = request.method()
    if (method === 'GET') return send(route, read(path, url.searchParams))

    const write: RecordedWrite = {
      method,
      path,
      key: request.headers()['idempotency-key'] ?? null,
      body: request.postDataJSON(),
    }
    mock.writes.push(write)
    return send(route, mock.reply?.(write, mock) ?? handleWrite(write, url.searchParams))
  })

  const page1 = (items: unknown[]) => ({ items, next_cursor: null, total: null })

  function read(path: string, params: URLSearchParams): MockReply {
    const ok = (data: unknown): MockReply => ({ status: 200, data })
    if (path === '/subscriptions') return ok({ ...page1(listSubs(params)), event_cursor: 200 })
    if (path === '/subscriptions/video-extensions') return ok(['mkv', 'mp4', 'ts'])
    if (path.startsWith('/subscriptions/discover/')) return ok({ items: [], next_page: null })
    if (path === '/subscription-defaults') return ok(makeDefaults())
    if (path === '/cloud-accounts') return ok([makeCloudAccount()])
    if (path === '/directories') return ok(page1([makeDirEntry()]))
    if (path === '/strm-profiles') return ok(page1([makeStrmProfile()]))
    if (path === '/catalog/search') return ok(page1(searchCatalog(params)))

    const title = path.match(/^\/catalog\/(tv|movie)\/(\d+)$/)
    if (title) {
      const found = mock.catalog.find((t) => t.media_type === title[1] && t.id === Number(title[2]))
      if (!found) return notFound('TMDB 上没有这部作品')
      const season = params.get('season')
      if (season === null) return ok(found)
      const count = found.seasons?.find((s) => s.season_number === Number(season))?.episode_count
      return ok(makeCatalogSeason(Number(season), count ?? 0))
    }

    const sub = path.match(/^\/subscriptions\/([^/]+)(?:\/(items|runs|sources))?$/)
    const found = sub ? mock.subs.get(decodeURIComponent(sub[1])) : undefined
    if (!sub || !found) return notFound('订阅不存在')
    if (sub[2] === 'items') return ok(page1(mock.items.get(found.subscription_id) ?? []))
    if (sub[2] === 'runs') return ok(page1([]))
    if (sub[2] === 'sources') return ok({ ...page1([]), revision: found.revision })
    return ok(found)
  }

  function listSubs(params: URLSearchParams): SubscriptionView[] {
    const title = params.get('title')
    const lifecycle = params.get('lifecycle')
    return [...mock.subs.values()].filter(
      (sub) =>
        (!lifecycle || sub.lifecycle === lifecycle) &&
        (!title || `${sub.title} ${sub.display_name ?? ''}`.includes(title)),
    )
  }

  function searchCatalog(params: URLSearchParams): CatalogTitle[] {
    const query = params.get('query') ?? ''
    return mock.catalog.filter(
      (t) =>
        t.media_type === params.get('media_type') &&
        `${t.name ?? ''} ${t.original_name ?? ''}`.includes(query),
    )
  }

  function handleWrite(write: RecordedWrite, params: URLSearchParams): MockReply {
    const body = (write.body ?? {}) as Record<string, unknown>
    if (write.method === 'POST' && write.path === '/subscriptions') return create(body)

    const one = write.path.match(/^\/subscriptions\/([^/]+)$/)
    const sub = one ? mock.subs.get(decodeURIComponent(one[1])) : undefined
    if (!one || !sub) return notFound('订阅不存在')
    const expected = Number(body.expected_revision ?? params.get('expected_revision'))
    if (expected !== sub.revision) {
      return {
        status: 409,
        data: {
          code: 'REVISION_CONFLICT',
          message: '订阅已被其他操作修改',
          details: { current_revision: sub.revision },
        },
      }
    }
    if (write.method !== 'PATCH') return notFound('这个假后端没接这个写请求')
    const { expected_revision: _expected, policy, ...fields } = body
    const next = {
      ...sub,
      ...fields,
      ...(policy ? { policy: { ...sub.policy, ...(policy as object) } } : {}),
      revision: sub.revision + 1,
      updated_at: new Date().toISOString(),
    } as SubscriptionView
    mock.subs.set(sub.subscription_id, next)
    return { status: 200, data: next }
  }

  function create(body: Record<string, unknown>): MockReply {
    const runNow = body.run_immediately === true
    const sub = makeSubscription({
      subscription_id: `sub_${String(body.tmdb_id)}`,
      title: String(body.title),
      tmdb_id: Number(body.tmdb_id),
      media_type: body.media_type as SubscriptionView['media_type'],
      display_name: (body.display_name as string | undefined) ?? null,
      lifecycle: body.lifecycle as SubscriptionView['lifecycle'],
      revision: 1,
      selection: body.selection as SubscriptionView['selection'],
      target: body.target as SubscriptionView['target'],
      strm_profile_id: (body.strm_profile_id as string | null) ?? null,
      latest_job_id: runNow ? 'job_first' : null,
      latest_job_state: runNow ? 'queued' : null,
      last_outcome: null,
      last_run_at: null,
      last_saved_at: null,
      progress: { wanted: 0, verified: 0, strm_committed: 0, unknown: 0 },
    })
    mock.subs.set(sub.subscription_id, sub)
    const initial_job = runNow
      ? { job_id: 'job_first', state: 'queued', attempt_no: 1, revision: 1, created: true }
      : null
    return { status: 201, data: { subscription: sub, initial_job } }
  }

  return mock
}
