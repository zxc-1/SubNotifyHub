import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_crawler 业务流程', () => {
  test('海报墙加载：KPI + PosterGrid 渲染 mock 海报', async ({ page }) => {
    await authAndMock(page)

    // 提供包含多条海报的 mock，便于断言筛选行为
    // crawler 用 absolute PREFIX '/admin/crawler/api'，被 ApiClient base '/admin/api' 拼成
    // /admin/api/admin/crawler/api/posters —— 用模糊匹配兼容
    await page.route('**/crawler/api/posters', async (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: [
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
            ],
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })

    // KPI 区块（meta-chip 替代旧 .kpi）
    await expect(page.locator('.meta-chip').filter({ hasText: '24h 新增' })).toBeVisible()
    await expect(page.locator('.meta-chip').filter({ hasText: '已投递' })).toBeVisible()

    // 初始无筛选时 PosterGrid 应有 2 张海报卡
    await expect(page.locator('.poster-card')).toHaveCount(2, { timeout: 5_000 })

    // 筛选条 + 搜索框可见
    await expect(page.locator('#searchInput')).toBeVisible()
  })

  test('搜索筛选：输入关键字命中数变化', async ({ page }) => {
    await authAndMock(page)

    await page.route('**/crawler/api/posters', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: [
            {
              id: 'p1',
              title: 'Alpha Movie',
              cover: '',
              source: 'sht',
              status: 'pending',
              ts: Date.now(),
              tags: [],
            },
            {
              id: 'p2',
              title: 'Beta Movie',
              cover: '',
              source: 'sht',
              status: 'pending',
              ts: Date.now(),
              tags: [],
            },
            {
              id: 'p3',
              title: 'Alpha Show',
              cover: '',
              source: 'sht',
              status: 'pending',
              ts: Date.now(),
              tags: [],
            },
          ],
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

  test('详情弹层：番号 / Emby / 画廊 / rank / 第三方补全（后端真实合同形状）', async ({ page }) => {
    await authAndMock(page)

    // 列表 mock：一条带 number/emby 的海报
    await page.route('**/crawler/api/posters', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: [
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
                { article_id: '2', score: 86, title: 'SSIS-001 中文字幕 1080p', reasons: ['subtitle', '1080p'] },
              ],
            },
            externalMeta: { status: 'missing', provider: 'javdb' },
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

    // 番号 + Emby 状态 + rank 分数 + 第三方补全按钮（number 存在时可点）
    await expect(modal).toContainText('SSIS-001')
    await expect(modal).toContainText('未入库')
    await expect(modal).toContainText('86')
    await expect(modal.getByText('第三方资料未补全')).toBeVisible()
    await expect(modal.locator('[data-test="external-meta-refresh"]')).toBeVisible()
  })

  test('跳转到任务面板：URL 进入 TasksPage 渲染 hero-status + tasks-table', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })

    // 直接通过 URL 进入任务面板
    await page.goto('/admin/crawler/tasks', { waitUntil: 'domcontentloaded' })

    // TasksPage 主结构：hero-status 区域 + tasks-table-title h2 "任务"
    await expect(page.locator('#heroStatus')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('heading', { level: 2, name: '任务' })).toBeVisible()
    await expect(page.locator('#btnNewTask')).toBeVisible()
  })
})
