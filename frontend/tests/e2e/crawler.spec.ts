import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_crawler 业务流程', () => {
  test('海报墙加载：区头总数 + PosterGrid 渲染 mock 海报', async ({ page }) => {
    await authAndMock(page)

    // 提供包含多条海报的 mock，便于断言筛选行为
    // crawler 用 absolute PREFIX '/admin/crawler/api'，被 ApiClient base '/admin/api' 拼成
    // /admin/api/admin/crawler/api/posters —— 用模糊匹配兼容
    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() === 'GET') {
        const items = [
          {
            id: 'p1',
            title: 'Movie Alpha',
            cover: '',
            source: 'sht',
            status: 'pending',
            ts: Date.now(),
            tags: [],
          },
          {
            id: 'p2',
            title: 'Movie Beta',
            cover: '',
            source: 't66y',
            status: 'pending',
            ts: Date.now(),
            tags: [],
          },
        ]
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { items, total: items.length, offset: 0, limit: 25 },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })

    // 头部大号总数
    await expect(page.locator('#wallCount')).toHaveText('2')

    // 初始无筛选时 PosterGrid 应有 2 张海报卡
    await expect(page.locator('.poster-card')).toHaveCount(2, { timeout: 5_000 })

    // 筛选条 + 搜索框可见
    await expect(page.locator('#searchInput')).toBeVisible()
  })

  test('搜索筛选：输入关键字命中数变化', async ({ page }) => {
    await authAndMock(page)

    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const all = [
        { id: 'p1', title: 'Alpha Movie', cover: '', source: 'sht', status: 'pending', ts: Date.now(), tags: [] },
        { id: 'p2', title: 'Beta Movie', cover: '', source: 'sht', status: 'pending', ts: Date.now(), tags: [] },
        { id: 'p3', title: 'Alpha Show', cover: '', source: 'sht', status: 'pending', ts: Date.now(), tags: [] },
      ]
      // 搜索已服务端化：按 URL 的 q 参数过滤，模拟后端命中。
      const q = new URL(route.request().url()).searchParams.get('q')?.trim().toLowerCase() ?? ''
      const items = q ? all.filter((p) => p.title.toLowerCase().includes(q)) : all
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { items, total: items.length, offset: 0, limit: 25 },
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })

    // 初始 3 张海报
    await expect(page.locator('.poster-card')).toHaveCount(3, { timeout: 5_000 })

    await page.locator('#searchInput').fill('Alpha')
    // 搜索条件经 debounce 后变 2
    await expect(page.locator('.poster-card')).toHaveCount(2, { timeout: 3_000 })
  })

  test('筛选和页码写进 URL：刷新后还在同一屏，换筛选不把页面拉回顶部', async ({ page }) => {
    await authAndMock(page)
    const seen: string[] = []
    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const url = new URL(route.request().url())
      seen.push(url.search)
      const offset = Number(url.searchParams.get('offset') ?? 0)
      const items = Array.from({ length: 28 }, (_, i) => ({
        id: `u-${offset + i}`,
        title: `Url Movie ${offset + i}`,
        cover: '',
        source: 'sht',
        status: 'new',
        ts: Date.now(),
        tags: [],
      }))
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items, total: 280, offset, limit: 28 } }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card')).toHaveCount(28, { timeout: 5_000 })

    // 用 DOM click：Playwright 的 click 会先把按钮滚进视口，测不出路由有没有动滚动位置
    await page.evaluate(() => window.scrollTo(0, 100))
    await page.locator('[data-test="wall-emby"] button[data-value="out"]').evaluate((el) => (el as HTMLElement).click())
    await expect(page).toHaveURL(/[?&]emby=out/)
    await expect(page.locator('.poster-card').first()).toBeVisible()
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0)

    await page.locator('#pager button', { hasText: /^2$/ }).click()
    await expect(page).toHaveURL(/[?&]page=2/)

    seen.length = 0
    await page.reload({ waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card').first()).toContainText('Url Movie 28')
    await expect(page.locator('[data-test="wall-emby"] button[data-value="out"]')).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(seen.length).toBe(1)
    expect(seen[0]).toContain('emby=out')
    expect(seen[0]).toContain('offset=28')
  })

  test('详情里用方向键切换到下一张，跨页也能接着看', async ({ page }) => {
    await authAndMock(page)
    const poster = (i: number) => ({
      id: `k-${i}`,
      title: `Key Movie ${i}`,
      cover: '',
      source: 'sht',
      status: 'new',
      ts: Date.now(),
      tags: [],
    })
    await page.route(/\/crawler\/api\/posters\/k-\d+$/, async (route) => {
      const i = Number(new URL(route.request().url()).pathname.split('-').pop())
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: poster(i) }),
      })
    })
    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? 0)
      const items = Array.from({ length: 28 }, (_, i) => poster(offset + i))
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items, total: 56, offset, limit: 28 } }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card')).toHaveCount(28, { timeout: 5_000 })
    await page.locator('.poster-card[data-id="k-26"] .poster-hit').click()
    const title = page.locator('#posterModal .poster-detail-title')
    await expect(title).toHaveText('Key Movie 26')

    await page.keyboard.press('ArrowRight')
    await expect(title).toHaveText('Key Movie 27')
    await page.keyboard.press('ArrowRight')
    await expect(title).toHaveText('Key Movie 28')
    await expect(page).toHaveURL(/[?&]page=2/)
    await page.keyboard.press('ArrowLeft')
    await expect(title).toHaveText('Key Movie 27')
  })

  test('浅色主题下海报卡保留自己的悬浮过渡（颜色过渡只在切主题时生效）', async ({ page }) => {
    await authAndMock(page)
    await page.addInitScript(() => localStorage.setItem('snh_theme', 'light'))
    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card').first()).toBeVisible({ timeout: 5_000 })
    const props = await page
      .locator('.poster-frame')
      .first()
      .evaluate((el) => getComputedStyle(el).transitionProperty)
    expect(props).toContain('transform')
  })

  test('减弱动效时海报不做依次浮入，一出现就在最终位置', async ({ page }) => {
    // playwright.config 统一开了 reducedMotion: 'reduce'。全局减弱动效规则只把时长压到 0.01ms、不清延迟，
    // 入场动画又是 fill-mode both：靠后的卡片会在最长 0.5 s 的延迟里停在缩小 + 透明的起始帧，
    // 量到的位置偏几像素，点击时还会被 Playwright 判成「不稳定」、换个对齐方式滚动后重试。
    await authAndMock(page)
    const posters = Array.from({ length: 12 }, (_, i) => ({
      id: `still-${i}`,
      title: `Still Movie ${i}`,
      cover: '',
      source: 'sht',
      status: 'new',
      ts: Date.now(),
      tags: [],
    }))
    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { items: posters, total: posters.length, offset: 0, limit: 25 },
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card')).toHaveCount(posters.length, { timeout: 10_000 })
    // 卡片本身和它在网格里的外层格子都不该挂动画；卡片内部的状态小圆点之类不影响卡片位置，不算
    const animated = await page.evaluate(() => {
      const grid = document.querySelector('#posterGrid')
      const names: string[] = []
      document.querySelectorAll('#posterGrid .poster-card').forEach((card) => {
        for (let el: Element | null = card; el && el !== grid; el = el.parentElement) {
          el.getAnimations().forEach((animation) =>
            names.push((animation as CSSAnimation).animationName),
          )
        }
      })
      return names
    })
    expect(animated).toEqual([])
  })

  test('从中段打开并关闭详情时保持海报墙滚动位置', async ({ page }) => {
    await authAndMock(page)

    const posters = Array.from({ length: 16 }, (_, i) => ({
      id: `scroll-${i}`,
      title: `Scroll Movie ${i}`,
      cover: '',
      source: 'sht',
      status: 'new',
      ts: Date.now(),
      tags: [],
    }))

    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { items: posters, total: posters.length, offset: 0, limit: 25 },
        }),
      })
    })
    await page.route(/\/crawler\/api\/posters\/scroll-\d+$/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const id = route.request().url().match(/(scroll-\d+)$/)?.[1] ?? 'scroll-0'
      const poster = posters.find((item) => item.id === id) ?? posters[0]
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { ...poster, desc: 'detail' },
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card')).toHaveCount(posters.length, { timeout: 10_000 })

    await page.evaluate(() => window.scrollTo(0, 500))
    const before = await page.evaluate(() => window.scrollY)
    const visibleIndex = await page.evaluate(() => {
      const index = [...document.querySelectorAll<HTMLElement>('.poster-card')].findIndex((item) => {
        const rect = item.getBoundingClientRect()
        return rect.top >= 0 && rect.bottom <= window.innerHeight
      })
      if (index < 0) throw new Error('no visible poster card')
      return index
    })
    const beforeCard = await page.locator('.poster-card').nth(visibleIndex).evaluate((element) => {
      const rect = element.getBoundingClientRect()
      return { top: rect.top, left: rect.left }
    })
    await page.locator('.poster-card').nth(visibleIndex).click()

    await expect(page.locator('#posterModal')).toBeVisible({ timeout: 5_000 })
    const duringCard = await page.locator('.poster-card').nth(visibleIndex).evaluate((element) => {
      const rect = element.getBoundingClientRect()
      return { top: rect.top, left: rect.left }
    })
    expect(duringCard.top).toBeCloseTo(beforeCard.top, 0)
    expect(duringCard.left).toBeCloseTo(beforeCard.left, 0)
    await page.locator('[data-test="poster-close"]').click()
    await expect(page.locator('#posterModal')).toHaveCount(0)
    expect(await page.evaluate(() => window.scrollY)).toBe(before)
  })

  test('海报墙到达文档底部后继续滚轮不产生额外空白距离', async ({ page }) => {
    await authAndMock(page)

    const posters = Array.from({ length: 24 }, (_, i) => ({
      id: `bottom-${i}`,
      title: `Bottom Movie ${i}`,
      cover: '',
      source: 'sht',
      status: 'new',
      ts: Date.now(),
      tags: [],
    }))
    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { items: posters, total: posters.length, offset: 0, limit: 25 },
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card')).toHaveCount(posters.length, { timeout: 10_000 })
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    const before = await page.evaluate(() => window.scrollY)
    const bottomGap = await page.locator('.poster-card').last().evaluate((element) =>
      Math.round(window.innerHeight - element.getBoundingClientRect().bottom),
    )

    await page.mouse.move(400, 400)
    await page.mouse.wheel(0, 2_000)
    await page.waitForTimeout(100)

    // 页面本身保留约 60px 底部留白；Teleport 宿主若误入文档流，这里会多出整整一屏。
    expect(bottomGap).toBeLessThanOrEqual(100)
    expect(await page.evaluate(() => window.scrollY)).toBe(before)
    expect(
      await page.evaluate(
        () => window.scrollY + window.innerHeight === document.documentElement.scrollHeight,
      ),
    ).toBe(true)
  })

  test('详情弹层：番号 / Emby / 画廊 / rank / 第三方补全（后端真实合同形状）', async ({ page }) => {
    await authAndMock(page)

    // 列表 mock：一条带 number/emby 的海报
    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: [
              {
                id: 'p1',
                tid: '1031190',
                title: 'SSIS-001 中文字幕 1080p',
                cover: '',
                source: 'sht',
                section: '高清中文字幕',
                status: 'new',
                ts: Date.now(),
                tags: [],
                number: 'SSIS-001',
                emby: false,
              },
            ],
            total: 1,
            offset: 0,
            limit: 25,
          },
        }),
      })
    })

    // 详情 mock：按后端 poster_detail() BFF 真实字段形状
    await page.route(/\/crawler\/api\/posters\/[^/]+$/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            id: 'p1',
            tid: '1031190',
            title: 'SSIS-001 中文字幕 1080p',
            source: 'sht',
            section: '高清中文字幕',
            cover: '/admin/crawler/api/posters/p1/cover',
            link: 'https://example.test/t/1',
            status: 'new',
            ts: Date.now(),
            desc: '本地摘要',
            tags: ['中文字幕'],
            previewUrls: ['https://picsum.photos/seed/g1/300/200'],
            number: 'SSIS-001',
            emby: false,
            rank: {
              groupKey: 'n:ssis-001',
              bestArticleId: '2',
              candidates: [
                { article_id: '2', score: 86, title: 'SSIS-001 中文字幕 4K', reasons: ['subtitle', '1080p'] },
              ],
            },
            externalMeta: {
              status: 'fresh',
              provider: 'javdb',
              runtime: '120 分钟',
              director: '导演A',
              studio: '片商A',
              label: '发行商A',
              series: '系列A',
              actors: ['演员A'],
              fetchedAt: '2026-07-09T00:00:00Z',
            },
          },
          error: null,
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('.poster-card')).toHaveCount(1, { timeout: 5_000 })

    // 打开详情弹层
    await page.locator('.poster-card').first().click()
    const modal = page.locator('#posterModal')
    await expect(modal).toBeVisible({ timeout: 5_000 })

    // 番号 + Emby 状态 + rank 分数（在版本选择里）+ 第三方补全按钮（number 存在时可点）
    await expect(modal).toContainText('SSIS-001')
    await expect(modal).toContainText('未入库')
    await modal.locator('[data-test="version-toggle"]').click()
    await expect(modal.locator('[data-test="candidate-picker"]')).toContainText('86')
    await expect(modal).toContainText('120 分钟')
    await expect(modal).toContainText('导演A')
    await expect(modal).toContainText('发行商A')
    await expect(modal).toContainText('系列A')
    await expect(modal.locator('[data-test="external-meta-refresh"]')).toBeVisible()
  })

  test('详情打开后自动补全第三方字段，无需点击补全按钮', async ({ page }) => {
    await authAndMock(page)

    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: [
              {
                id: 'p-auto',
                tid: '1031190',
                title: 'SSIS-001 中文字幕 1080p',
                cover: '',
                source: 'sht',
                section: '高清中文字幕',
                status: 'new',
                ts: Date.now(),
                tags: [],
                number: 'SSIS-001',
                emby: false,
              },
            ],
            total: 1,
            offset: 0,
            limit: 25,
          },
        }),
      })
    })

    await page.route(/\/crawler\/api\/posters\/p-auto$/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            id: 'p-auto',
            tid: '1031190',
            title: 'SSIS-001 中文字幕 1080p',
            source: 'sht',
            section: '高清中文字幕',
            cover: '/admin/crawler/api/posters/p-auto/cover',
            link: 'https://example.test/t/1',
            status: 'new',
            ts: Date.now(),
            desc: '本地摘要',
            tags: ['中文字幕'],
            previewUrls: [],
            number: 'SSIS-001',
            emby: false,
            externalMeta: { status: 'missing', provider: 'javdb' },
          },
        }),
      })
    })

    let refreshUrl = ''
    await page.route('**/crawler/api/posters/p-auto/external-meta/refresh**', async (route) => {
      refreshUrl = route.request().url()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            externalMeta: {
              status: 'fresh',
              provider: 'javdb',
              runtime: '120 分钟',
              director: '导演A',
              studio: '片商A',
              label: '发行商A',
              series: '系列A',
              actors: ['演员A'],
              previewUrls: ['https://picsum.photos/seed/auto-1/300/200'],
              fetchedAt: '2026-07-09T00:00:00Z',
            },
          },
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({ timeout: 10_000 })
    await page.locator('.poster-card').first().click()

    const modal = page.locator('#posterModal')
    await expect(modal).toBeVisible({ timeout: 5_000 })
    await expect(modal).toContainText('120 分钟', { timeout: 5_000 })
    await expect(modal).toContainText('导演A')
    await expect(modal).toContainText('发行商A')
    await expect(modal).toContainText('系列A')
    expect(refreshUrl).toContain('force=false')
  })

  test('详情关闭后保持原始滚动位置，不把触发海报滚回视口', async ({ page }) => {
    await authAndMock(page)

    const posters = Array.from({ length: 24 }, (_, i) => ({
      id: `p-scroll-${i + 1}`,
      tid: `tid-${i + 1}`,
      title: `Scroll Movie ${i + 1}`,
      cover: '',
      source: 'sht',
      section: '高清中文字幕',
      status: 'new',
      ts: Date.now(),
      tags: [],
      number: `SSIS-${String(i + 1).padStart(3, '0')}`,
      emby: false,
    }))

    await page.route(/\/crawler\/api\/posters(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: posters,
            total: posters.length,
            offset: 0,
            limit: 25,
          },
        }),
      })
    })

    await page.route(/\/crawler\/api\/posters\/p-scroll-21$/, async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            id: 'p-scroll-21',
            tid: 'tid-21',
            title: 'Scroll Movie 21',
            source: 'sht',
            section: '高清中文字幕',
            cover: '',
            link: 'https://example.test/scroll/21',
            status: 'new',
            ts: Date.now(),
            desc: '本地摘要',
            tags: [],
            previewUrls: [],
            number: 'SSIS-021',
            emby: false,
          },
          error: null,
        }),
      })
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.poster-card')).toHaveCount(posters.length, { timeout: 10_000 })

    await page.evaluate(() => {
      window.scrollTo(0, 480)
    })
    const before = await page.evaluate(() => window.scrollY)

    const visibleIndex = await page.evaluate(() => {
      const index = [...document.querySelectorAll<HTMLElement>('.poster-card')].findIndex((item) => {
        const rect = item.getBoundingClientRect()
        return rect.top >= 0 && rect.bottom <= window.innerHeight
      })
      if (index < 0) throw new Error('no visible poster card')
      return index
    })
    await page.locator('.poster-card').nth(visibleIndex).click()

    const modal = page.locator('#posterModal')
    await expect(modal).toBeVisible({ timeout: 5_000 })
    await page.locator('[data-test="poster-close"]').click()
    await expect(modal).toBeHidden({ timeout: 5_000 })

    const after = await page.evaluate(() => window.scrollY)
    expect(after).toBe(before)
  })

  test('跳转到任务面板：URL 进入 TasksPage 渲染便当格 + 任务卡片墙', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })

    // 直接通过 URL 进入任务面板
    await page.goto('/admin/crawler/tasks', { waitUntil: 'domcontentloaded' })

    // TasksPage 主结构：便当格控制中心 + 卡片墙标题 h2 "任务"
    await expect(page.locator('[data-test="tasks-bento"]')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('heading', { level: 2, name: '任务' })).toBeVisible()
    await expect(page.locator('#btnNewTask')).toBeVisible()
  })
})

test.describe('admin_crawler 数据导入向导', () => {
  const PREVIEW_OK = {
    import_id: 'imp_e2e_1',
    file_name: 'nsfw.db',
    file_type: 'sqlite',
    file_size: 100,
    file_sha256: 'sha-e2e',
    expires_at: '2026-07-06T16:30:00Z',
    source_rows: 10,
    valid_rows: 10,
    invalid_rows: 0,
    insert_rows: 8,
    update_rows: 1,
    skip_rows: 1,
    stale_rows: 0,
    conflict_rows: 0,
    duplicate_identity_rows: 0,
    duplicate_source_magnet_groups: 0,
    current_article_rows: 0,
    sources: { sehuatang: 10 },
    warnings: [],
    errors: [],
    truncated_errors: false,
  }

  // preview 现在走后台 job：上传返回 queued preview job（kind=preview），轮询 jobs/** 到 succeeded 时统计在 job.preview。
  // preview job 与 apply job 共用 jobs/** 端点，靠 URL 里的 job_id 区分（preview -> pjob_*，apply -> job_*）。
  const PREVIEW_JOB_QUEUED = {
    job_id: 'pjob_e2e_1', import_id: 'imp_e2e_1', status: 'queued', kind: 'preview',
    phase: null, progress_rows: 0, total_rows: null, started_at: null, finished_at: null,
    result: null, preview: null, error: null,
  }
  function previewJobSucceeded(preview: Record<string, unknown> = PREVIEW_OK) {
    return {
      job_id: 'pjob_e2e_1', import_id: 'imp_e2e_1', status: 'succeeded', kind: 'preview',
      phase: 'done', progress_rows: 10, total_rows: 10,
      started_at: '2026-07-06T15:30:02Z', finished_at: '2026-07-06T15:30:05Z',
      result: null, preview, error: null,
    }
  }

  async function openImportModal(page: import('@playwright/test').Page) {
    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })
    await page.locator('[data-test="crawler-import-open"]').click()
    await expect(page.locator('#crawlerImportModal')).toBeVisible({ timeout: 5_000 })
  }

  async function selectImportFile(page: import('@playwright/test').Page, name = 'nsfw.db') {
    await page.locator('[data-test="import-file"]').setInputFiles({
      name,
      mimeType: 'application/octet-stream',
      buffer: Buffer.from([0x53,0x51,0x4c,0x69,0x74,0x65,0x20,0x66,0x6f,0x72,0x6d,0x61,0x74,0x20,0x33,0x00,0x6d,0x6f,0x63,0x6b]),
    })
  }

  test('preview 走 multipart（带 CSRF/Accept，不手动设 Content-Type），确认后 apply 再轮询到 succeeded', async ({
    page,
  }) => {
    await authAndMock(page)

    let previewContentType = ''
    let previewCsrf = ''
    let previewAccept = ''
    await page.route('**/crawler/api/import/preview', async (route) => {
      const headers = route.request().headers()
      previewContentType = headers['content-type'] ?? ''
      previewCsrf = headers['x-csrf-token'] ?? ''
      previewAccept = headers['accept'] ?? ''
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: PREVIEW_JOB_QUEUED }),
      })
    })

    let applyBody: Record<string, unknown> = {}
    await page.route('**/crawler/api/import/apply', async (route) => {
      applyBody = route.request().postDataJSON()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { job_id: 'job_e2e_1', import_id: 'imp_e2e_1', status: 'queued', kind: 'apply', phase: null, progress_rows: 0, total_rows: null, started_at: null, finished_at: null, result: null, preview: null, error: null },
        }),
      })
    })

    // jobs/** 同时服务 preview job（pjob_*）与 apply job（job_*）：靠 URL 里的 job_id 分派。
    // preview job 首次轮询即 succeeded 带 preview；apply job 在测试确认页面已展示
    // running/reading 之前保持 running，避免 1.5s 轮询间隔让短暂进度态在断言前消失。
    let allowApplySuccess = false
    await page.route('**/crawler/api/import/jobs/**', async (route) => {
      const url = route.request().url()
      if (url.includes('pjob_e2e_1')) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: previewJobSucceeded() }),
        })
      }
      const running = {
        job_id: 'job_e2e_1', import_id: 'imp_e2e_1', status: 'running', kind: 'apply', phase: 'reading',
        progress_rows: 5, total_rows: 10, started_at: '2026-07-06T15:30:02Z', finished_at: null, result: null, preview: null, error: null,
      }
      const succeeded = {
        job_id: 'job_e2e_1', import_id: 'imp_e2e_1', status: 'succeeded', kind: 'apply', phase: 'done',
        progress_rows: 10, total_rows: 10, started_at: '2026-07-06T15:30:02Z', finished_at: '2026-07-06T15:31:00Z',
        result: { applied: true, import_id: 'imp_e2e_1', insert_rows: 8, update_rows: 1, skip_rows: 1, stale_rows: 0, conflict_rows: 0, invalid_rows: 0, duplicate_identity_rows: 0, backup_id: 'bak_1', backup_name: '20260706-public.db', sources: { sehuatang: 10 }, warnings: [] },
        preview: null, error: null,
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: allowApplySuccess ? succeeded : running }),
      })
    })

    await openImportModal(page)
    await selectImportFile(page)

    // preview 成功 → previewReady，展示统计
    await expect(page.locator('[data-test="import-state"]')).toHaveText('previewReady', { timeout: 5_000 })
    // 统计卡结构为「值 + 标签」两 span，渲染文本是「8新增」（值在前）。
    await expect(page.locator('.import-stats')).toContainText('8新增')

    // multipart 断言：带 CSRF + Accept，boundary 自动生成，未被手动改写为 application/json
    expect(previewContentType).toContain('multipart/form-data')
    expect(previewContentType).toContain('boundary=')
    expect(previewCsrf).toBe('test-csrf')
    expect(previewAccept).toContain('application/json')

    // 确认导入 → apply → polling
    await page.locator('[data-test="import-confirm"]').click()
    await expect(page.locator('[data-test="import-state"]')).toHaveText('polling', { timeout: 5_000 })
    // apply body 用 import_id + confirm，不二次上传文件
    expect(applyBody).toMatchObject({ import_id: 'imp_e2e_1', confirm: true })
    // 轮询进度展示
    await expect(page.locator('#crawlerImportModal')).toContainText('正在读取')
    allowApplySuccess = true

    // 轮询到 succeeded → done
    await expect(page.locator('[data-test="import-state"]')).toHaveText('done', { timeout: 5_000 })
    await expect(page.locator('#crawlerImportModal')).toContainText('导入完成')
  })

  test('preview 返回 errors 时进入 previewBlocked，确认按钮禁用且不发起 apply', async ({ page }) => {
    await authAndMock(page)

    // preview job succeeded，但 job.preview 带 blocking errors → previewBlocked。
    await page.route('**/crawler/api/import/preview', async (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: PREVIEW_JOB_QUEUED }),
      }),
    )
    await page.route('**/crawler/api/import/jobs/**', async (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: previewJobSucceeded({ ...PREVIEW_OK, errors: [{ code: 'INVALID_IMPORT_SOURCE', message: '未知来源 foobar' }] }),
        }),
      }),
    )

    let applyCalled = false
    await page.route('**/crawler/api/import/apply', async (route) => {
      applyCalled = true
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, data: {} }) })
    })

    await openImportModal(page)
    await selectImportFile(page)

    await expect(page.locator('[data-test="import-state"]')).toHaveText('previewBlocked', { timeout: 5_000 })
    await expect(page.locator('.import-notes-error')).toContainText('未知来源 foobar')
    await expect(page.locator('[data-test="import-confirm"]')).toBeDisabled()

    // 确认按钮禁用，点击不发起 apply
    await page.locator('[data-test="import-confirm"]').click({ force: true }).catch(() => {})
    expect(applyCalled).toBe(false)
  })

  test('polling 期间点击顶部任务导航被拦截并提示导入进行中', async ({ page }) => {
    await authAndMock(page)

    await page.route('**/crawler/api/import/preview', async (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, data: PREVIEW_JOB_QUEUED }) }),
    )
    await page.route('**/crawler/api/import/apply', async (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { job_id: 'job_e2e_2', import_id: 'imp_e2e_1', status: 'queued', kind: 'apply', phase: null, progress_rows: 0, total_rows: null, started_at: null, finished_at: null, result: null, preview: null, error: null } }),
      }),
    )
    // jobs/** 分派：preview job（pjob_*）首轮即 succeeded；apply job（job_*）长期 running，保持 polling。
    await page.route('**/crawler/api/import/jobs/**', async (route) => {
      if (route.request().url().includes('pjob_e2e_1')) {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, data: previewJobSucceeded() }) })
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { job_id: 'job_e2e_2', import_id: 'imp_e2e_1', status: 'running', kind: 'apply', phase: 'reading', progress_rows: 3, total_rows: 10, started_at: '2026-07-06T15:30:02Z', finished_at: null, result: null, preview: null, error: null } }),
      })
    })

    await openImportModal(page)
    await selectImportFile(page)
    await expect(page.locator('[data-test="import-state"]')).toHaveText('previewReady', { timeout: 5_000 })
    await page.locator('[data-test="import-confirm"]').click()
    await expect(page.locator('[data-test="import-state"]')).toHaveText('polling', { timeout: 5_000 })

    // 点击顶部任务链接被 route guard 拦截，仍停留海报墙。
    // dispatchEvent 直接在 link 元素上派发 click，绕过 modal overlay 的命中测试，
    // 触发 router-link 的 SPA 导航处理，从而验证 route guard 本身拦截导航（而非仅靠 overlay 物理遮挡）。
    await page.locator('#btnGotoTasks').dispatchEvent('click')
    await expect(page).toHaveURL(/\/admin\/crawler$/)
    await expect(page.locator('.toast, [role="status"], [role="alert"]').filter({ hasText: '导入进行中' }).first()).toBeVisible({ timeout: 3_000 })
  })

  test('连续导入两份文件：done 后继续导入下一份可回到 previewReady', async ({ page }) => {
    await authAndMock(page)

    await page.route('**/crawler/api/import/preview', async (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, data: PREVIEW_JOB_QUEUED }) }),
    )
    await page.route('**/crawler/api/import/apply', async (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { job_id: 'job_e2e_1', import_id: 'imp_e2e_1', status: 'queued', kind: 'apply', phase: null, progress_rows: 0, total_rows: null, started_at: null, finished_at: null, result: null, preview: null, error: null } }),
      }),
    )
    // jobs/** 分派：两份文件的 preview job（pjob_*）都首轮 succeeded；apply job（job_*）直接 succeeded。
    await page.route('**/crawler/api/import/jobs/**', async (route) => {
      if (route.request().url().includes('pjob_e2e_1')) {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, data: previewJobSucceeded() }) })
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            job_id: 'job_e2e_1',
            import_id: 'imp_e2e_1',
            status: 'succeeded',
            kind: 'apply',
            phase: 'done',
            progress_rows: 10,
            total_rows: 10,
            started_at: '2026-07-06T15:30:02Z',
            finished_at: '2026-07-06T15:31:00Z',
            result: { applied: true, import_id: 'imp_e2e_1', insert_rows: 8, update_rows: 1, skip_rows: 1, stale_rows: 0, conflict_rows: 0, invalid_rows: 0, duplicate_identity_rows: 0, backup_id: 'bak_1', backup_name: '20260706-public.db', sources: { sehuatang: 10 }, warnings: [] },
            preview: null,
            error: null,
          },
        }),
      })
    })

    await openImportModal(page)

    // 第一份：预检 -> 确认 -> 轮询到 done
    await selectImportFile(page, 'sehuatang.csv')
    await expect(page.locator('[data-test="import-state"]')).toHaveText('previewReady', { timeout: 5_000 })
    await page.locator('[data-test="import-confirm"]').click()
    await expect(page.locator('[data-test="import-state"]')).toHaveText('done', { timeout: 5_000 })

    // done 后「继续导入下一份」回到 idle
    await page.locator('[data-test="import-next"]').click()
    await expect(page.locator('[data-test="import-state"]')).toHaveText('idle', { timeout: 5_000 })

    // 第二份：再次预检可回到 previewReady
    await selectImportFile(page, 'x1080x.csv')
    await expect(page.locator('[data-test="import-state"]')).toHaveText('previewReady', { timeout: 5_000 })
  })

  test('导入进行中打开改密页：浮岛接回进度，且不被改密页外壳盖住', async ({ page }) => {
    await authAndMock(page)

    const running = {
      job_id: 'job_e2e_pw', import_id: 'imp_e2e_pw', status: 'running', kind: 'apply', phase: 'reading',
      progress_rows: 4, total_rows: 10, started_at: '2026-07-06T15:30:02Z', finished_at: null, result: null, preview: null, error: null,
    }
    // jobs/active 也匹配 jobs/**：同一个 handler 按 URL 分派，先注册的路由会被后注册的覆盖。
    await page.route('**/crawler/api/import/jobs/**', async (route) => {
      const data = route.request().url().includes('/import/jobs/active') ? { active: true, job: running } : running
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, data }) })
    })

    await page.goto('/password', { waitUntil: 'domcontentloaded' })
    await expect(page).toHaveURL(/\/password$/)

    const dock = page.locator('[data-test="import-dock"]')
    await expect(dock).toBeVisible({ timeout: 5_000 })
    // 浮岛 Teleport 到 body：确认它的中心点没有被改密页的外壳/背景层盖住。
    const top = await dock.evaluate((el) => {
      const r = el.getBoundingClientRect()
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      const describe = (n: Element | null) => {
        if (!n) return 'null'
        const s = getComputedStyle(n)
        return `${n.tagName.toLowerCase()}.${String(n.className).trim().replace(/\s+/g, '.')} z=${s.zIndex} position=${s.position}`
      }
      const chain: string[] = []
      for (let n: Element | null = hit; n && chain.length < 5; n = n.parentElement) chain.push(describe(n))
      return { onTop: hit !== null && el.contains(hit), hit: chain.join(' < '), dock: describe(el.parentElement) }
    })
    expect(top.onTop, `浮岛（父层 ${top.dock}）被盖住：${top.hit}`).toBe(true)
  })
})
