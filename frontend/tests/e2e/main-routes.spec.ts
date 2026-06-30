import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

const MAIN_ROUTES: Array<{ path: string; title: string | RegExp; name: string; selector?: string }> = [
  { path: '/dashboard', title: /你的.*私人.*影视库/, name: 'dashboard' },
  { path: '/admin/config', title: '集成总线', name: 'config', selector: '.service-rail' },
  { path: '/admin/crawler', title: '海报墙', name: 'crawler' },
  { path: '/admin/dedup', title: '去重', name: 'dedup', selector: '.media-tabs-primary' },
  { path: '/admin/hotlist', title: '热榜', name: 'hotlist', selector: '.media-tabs-primary' },
]

for (const route of MAIN_ROUTES) {
  test.describe(`${route.name} page`, () => {
    test(`renders PageHeader when authenticated`, async ({ page }) => {
      await authAndMock(page)
      await page.goto(route.path, { waitUntil: 'domcontentloaded' })

      const locator = route.selector
        ? page.locator(route.selector)
        : page.getByRole('heading', { level: 1, name: route.title })
      await expect(locator).toBeVisible({ timeout: 10_000 })
    })
  })
}

test.describe('cross-route navigation', () => {
  test('TopBar nav links navigate between main routes', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })

    // TopBar 顶部横向 nav 渲染 4 个 tab；点 "配置" 跳 /admin/config
    const configLink = page.locator('nav.nav a[href="/admin/config"]').first()
    await configLink.click()
    await expect(page).toHaveURL(/\/admin\/config/)
    await expect(page.locator('.service-rail')).toBeVisible({
      timeout: 10_000,
    })
  })
})
