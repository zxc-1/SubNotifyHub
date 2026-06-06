import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

// 跨路由生效的全局交互：主题切换 / ⌘K 命令面板。
// 不进具体业务页，dashboard 已能复现 TopBar + CmdPalette。
test.describe('global interactions', () => {
  test('ThemeToggle flips data-theme between dark and light', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })

    const themeBefore = await page.evaluate(() => document.documentElement.dataset.theme)
    expect(['dark', 'light']).toContain(themeBefore)

    const toggle = page.getByRole('button', { name: /切换到(亮色|暗色)主题/ })
    await toggle.click()

    await expect
      .poll(() => page.evaluate(() => document.documentElement.dataset.theme), {
        timeout: 5_000,
      })
      .not.toBe(themeBefore)
  })

  test('Cmd+K opens the command palette and Esc closes it', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })

    await page.keyboard.press('Meta+K')
    await expect(page.locator('.cmd-overlay')).toBeVisible({ timeout: 5_000 })
    await expect(page.getByRole('dialog', { name: '命令面板' })).toBeVisible()

    await page.keyboard.press('Escape')
    await expect(page.locator('.cmd-overlay')).toBeHidden({ timeout: 5_000 })
  })
})
