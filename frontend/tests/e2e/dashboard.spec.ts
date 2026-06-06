import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_dashboard 业务流程', () => {
  test('卡片加载：4 个核心 section 都正常渲染', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })

    // 4 个 section 都应渲染，证明对应 store 切片都成功 unwrap envelope
    // Hero 三联 stat（近况）+ 服务状态 card + 入库趋势 card + 最近入库 card
    await expect(page.locator('.hero-stat-label', { hasText: '媒体总数' })).toBeVisible()
    await expect(page.locator('.card-title', { hasText: '服务状态' })).toBeVisible()
    await expect(page.locator('.card-title', { hasText: '入库趋势' })).toBeVisible()
    await expect(page.locator('.card-title', { hasText: '最近入库' })).toBeVisible()
  })

  test('卡片内容反映 mock 数据：近况统计渲染 mock 提供的具体数值', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })

    // helpers mock 的 /dashboard/stats 返回 media_total=1234；hero 第一张 stat 显示该数字
    await expect(page.locator('.hero-stat-value').first()).toHaveText('1234', { timeout: 5_000 })
  })

  test('刷新服务状态按钮：触发 dashboard store 重新拉取 services 切片', async ({ page }) => {
    await authAndMock(page)

    // 计 services endpoint 的请求次数
    let servicesCount = 0
    page.on('request', (req) => {
      if (req.url().includes('/dashboard/services')) servicesCount++
    })

    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })

    // 等到初次 loadServices 打完
    await expect.poll(() => servicesCount, { timeout: 10_000 }).toBeGreaterThanOrEqual(1)
    const initial = servicesCount

    // 点击服务状态卡上的刷新按钮（取代旧版 TopBar SyncPill）
    await page.locator('#btnRefreshServices').click()

    await expect.poll(() => servicesCount - initial, { timeout: 10_000 }).toBeGreaterThanOrEqual(1)
  })
})
