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
