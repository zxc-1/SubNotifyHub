import { expect, type Locator, type Page, type Route } from '@playwright/test'

// 注入登录态 + mock 所有 /admin/api/* 与 /admin/crawler/api/* 的最小可用响应。
//
// 路由匹配遵循 Playwright "最后注册者最先匹配"——具体 spec 可在 authAndMock 之后
// 调用 page.route() 覆盖某个 endpoint 的响应（例如断言请求 body 或返回错误）。
//
// 响应统一为后端 envelope: `{ success: true, data: <payload> }`。
// /dashboard/recent 是例外，按现有后端协议返回 `{ ok, source, items }`。
export async function authAndMock(page: Page) {
  await page.addInitScript(() => {
    ;(window as unknown as { __APP_CONFIG__: unknown }).__APP_CONFIG__ = {
      csrf: 'test-csrf',
      user: { name: 'admin' },
    }
  })

  await page.route('**/admin/session', async (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        data: { user: 'admin', must_change_password: false },
      }),
    }),
  )

  // 秒传媒体装饰的默认空响应。rapid 页加载后会自动 POST 此端点；vite preview 继承
  // server.proxy，未 mock 时请求会穿透到本机真后端（若在跑）→ 真实 401 → 前端误登出，
  // 整页跳回登录导致各种"element detached"假失败。需要具体数据的 spec 在
  // authAndMock 之后自行 page.route 覆盖（后注册者优先）。
  await page.route('**/api/netdisk-rapid/media/resolve', async (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true, data: { items: {} } }),
    }),
  )

  // Rapid 配置面板挂载后会立即读取来源状态。该请求若穿透到
  // 未登录的真后端会返回 401，导致全局鉴权退出并破坏后续页面交互。
  await page.route('**/api/netdisk-rapid/capabilities**', async (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        data: { mode: 'native', checked_at: '2026-01-01T00:00:00Z', providers: [] },
      }),
    }),
  )

  // 媒体管理页头在每个媒体子页都会取一次秒传计数快照（GET /api/netdisk-rapid/tasks?limit=1），
  // 用来点亮「秒传任务」tab 的进行中呼吸点。同上，未 mock 会穿透到真后端触发 401 登出；
  // 秒传相关 spec 会在 authAndMock 之后注册自己的 tasks 路由覆盖它（后注册者优先）。
  await page.route('**/api/netdisk-rapid/tasks?**', async (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        data: { items: [], next_cursor: null, status_counts: {} },
      }),
    }),
  )

  const handleMockedApi = async (route: Route) => {
    const url = route.request().url()
    const method = route.request().method()
    const reply = (body: unknown) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(body),
      })

    if (method === 'GET') {
      if (url.includes('/config/get')) {
        return reply({
          success: true,
          data: {
            config: {
              settings: { emby_base_url: '', emby_api_key: '', tmdb_api_key: '' },
              telegram: {},
              cloud115: {},
              hdhive: {},
              forward: {},
              notifier: {},
            },
          },
        })
      }
      if (url.includes('/dashboard/stats')) {
        return reply({
          success: true,
          data: {
            media_total: 1234,
            weekly_additions: 56,
            hotlist_count: 7,
            active_lists: 3,
            weekly_breakdown: { movie: 30, tv: 26 },
          },
        })
      }
      if (url.includes('/dashboard/services')) {
        return reply({
          success: true,
          data: {
            emby: { status: 'online', detail: 'OK', latency_ms: 23 },
            telegram: { status: 'online' },
            cloud115: { status: 'online' },
            mediahelp: { status: 'online' },
            updated_at: Date.now() / 1000,
          },
        })
      }
      if (url.includes('/dashboard/hotlist')) {
        return reply({
          success: true,
          data: { subscriptions: [], total_count: 0 },
        })
      }
      if (url.includes('/dashboard/recent')) {
        return reply({ ok: true, source: 'store', items: [] })
      }
      if (url.includes('/dashboard/chart')) {
        return reply({
          success: true,
          data: { labels: ['Mon', 'Tue'], values: [1, 2], range: 'week', total: 3 },
        })
      }
      if (url.includes('/crawler/api/posters/sections')) {
        return reply({ success: true, data: [] })
      }
      if (url.includes('/crawler/api/posters')) {
        return reply({
          success: true,
          data: {
            items: [
              {
                id: 'p1',
                title: 'Sample Movie',
                cover: '',
                source: 'sht',
                status: 'pending',
                ts: Date.now(),
                tags: [],
              },
            ],
            total: 1,
            offset: 0,
            limit: 25,
          },
        })
      }
      if (url.includes('/crawler/api/tasks')) {
        return reply({ success: true, data: [] })
      }
      if (url.includes('/crawler/api/meta')) {
        return reply({ success: true, data: {} })
      }
      if (url.includes('/crawler/api/task-dash')) {
        return reply({ success: true, data: {} })
      }
      if (url.includes('/crawler/api/stats/section-stock')) {
        return reply({ success: true, data: {} })
      }
      if (url.includes('/dedup/groups')) {
        return reply({
          success: true,
          data: { items: [], total: 0, page: 1, page_size: 20 },
        })
      }
      if (url.includes('/dedup/scan/active')) {
        return reply({ success: true, data: { active: false } })
      }
      if (url.includes('/dedup/monitor/config')) {
        return reply({
          success: true,
          data: { enabled: false, strategy: 'notify', score_threshold: 0.8 },
        })
      }
      if (url.includes('/dedup/monitor/logs')) {
        return reply({ success: true, data: { items: [], total: 0 } })
      }
      if (url.includes('/dedup/templates')) {
        return reply({ success: true, data: [] })
      }
      if (url.includes('/dedup/operations')) {
        return reply({ success: true, data: { items: [], total: 0 } })
      }
      if (url.includes('/hotlist/list')) {
        // hotlist API 不走 envelope unwrap，直接返回 payload
        return reply({
          builtins: [],
          subscriptions: [],
          snapshots: {},
          ignore_counts: {},
          pref_chat_id: 123456,
          default_rules: {},
        })
      }
      if (url.includes('/hotlist/builtins')) {
        return reply({ success: true, data: [] })
      }
      if (url.includes('/hotlist/default-rules')) {
        return reply({ success: true, data: {} })
      }

      if (url.includes('/netdisk-rapid/tasks')) {
        return reply({
          success: true,
          data: {
            items: [],
            next_cursor: null,
          },
        })
      }
      if (url.includes('/netdisk-rapid/batches/')) {
        return reply({
          success: true,
          data: {
            batch_id: 'batch-1',
            total_count: 1,
            success_count: 0,
            failed_count: 1,
            skipped_count: 0,
            running_count: 0,
            discovered_count: 1,
          },
        })
      }
    }

    if (method === 'POST' && url.includes('/crawler/api/posters/refresh')) {
      return reply({
        success: true,
        data: {
          items: [
            {
              id: 'p1',
              title: 'Sample Movie',
              cover: '',
              source: 'sht',
              status: 'pending',
              ts: Date.now(),
              tags: [],
            },
          ],
          total: 1,
          offset: 0,
          limit: 25,
        },
      })
    }

    // 默认成功 envelope（未细化的 POST/PUT/DELETE）
    return reply({ success: true, data: {} })
  }

  await page.route('**/admin/api/**', handleMockedApi)
  await page.route('**/admin/crawler/api/**', handleMockedApi)

  // 原生媒体后端默认「没部署」：顶栏和媒体页头每页都会读 /api/media/capabilities，
  // 未 mock 时会穿透到本机真后端（若在跑）→ 401 → 前端误登出。需要原生后端的 spec
  // 在 authAndMock 之后用 mockNativeMedia() 或自己的 page.route 覆盖（后注册者优先）。
  await page.route('**/api/media/**', async (route) =>
    route.fulfill({
      status: 404,
      contentType: 'application/json',
      body: JSON.stringify({ success: false, error: { code: 'NOT_FOUND', message: 'Not Found' } }),
    }),
  )
}

/**
 * 等 Vue <Transition> / <TransitionGroup> 的进场动画走完：Vue 在动画结束时才去掉 *-enter-* 类。
 * 只等 getAnimations() 为空不够：刚插入的第一帧 CSS 过渡还没开始，那时也是空的，
 * 元素还停在进场起点（透明、偏移），量到的位置和截图都不对。toBeVisible 也不管透明度。
 */
export async function waitForEnterTransition(el: Locator): Promise<void> {
  await expect(el).toBeVisible({ timeout: 5_000 })
  await expect(el).not.toHaveClass(/(^|\s)[\w-]+-enter-(from|active|to)(\s|$)/)
}

/**
 * 当前每个能用鼠标点的 toast × 和 containerSelector 里每个按钮有没有重叠（返回重叠的按钮文字）。
 * × 用鼠标点得到；它要是盖住抽屉 / 弹窗底部、浮动面板上的按钮，那块按钮就点不到了。
 * 只看中心点不够：× 压住按钮边上也会挡掉落在那里的点击。
 */
export async function buttonsCoveredByToastClose(
  page: Page,
  containerSelector: string,
): Promise<string[]> {
  return page.evaluate((selector) => {
    // 只算接鼠标的 ×：pointer-events:none 时点击会穿过去，压在按钮上也挡不住
    const closes = Array.from(document.querySelectorAll('.toast .toast-close'))
      .filter((el) => getComputedStyle(el).pointerEvents !== 'none')
      .map((el) => el.getBoundingClientRect())
    const buttons = Array.from(document.querySelectorAll(`${selector} button`))
    const overlaps = (a: DOMRect, b: DOMRect) =>
      a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom
    return buttons
      .filter((button) => closes.some((close) => overlaps(close, button.getBoundingClientRect())))
      .map((button) => (button.textContent || button.getAttribute('aria-label') || '').trim())
  }, containerSelector)
}
