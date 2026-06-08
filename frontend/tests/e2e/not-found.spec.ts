import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('not found page', () => {
  test('未知路由显示 404 并可点击回到首页', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/definitely-not-a-real-route', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: '找不到页面' })).toBeVisible({
      timeout: 10_000,
    })
    await page.getByRole('button', { name: '回到首页' }).click()
    await expect(page).toHaveURL(/\/dashboard$/)
    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })
  })
})
