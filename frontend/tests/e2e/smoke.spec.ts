import { test, expect } from '@playwright/test'

test.describe('SPA smoke', () => {
  test('root path redirects unauthenticated users to /login', async ({ page }) => {
    const responses: string[] = []
    page.on('response', (res) => {
      if (res.url().includes('/admin/api/')) responses.push(res.url())
    })

    await page.goto('/', { waitUntil: 'domcontentloaded' })

    await expect(page).toHaveURL(/\/login\?redirect=%?2?[fF]?\/?dashboard/)
    await expect(page).toHaveTitle('SubNotifyHub')
  })

  test('login page renders core form elements', async ({ page }) => {
    await page.goto('/login', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('dialog', { name: '管理员登录' })).toBeVisible()
    await expect(page.getByPlaceholder('用户名')).toBeVisible()
    await expect(page.getByPlaceholder('密码', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: '进入控制台' })).toBeVisible()
    await expect(page.getByRole('button', { name: '忘记密码？' })).toBeVisible()
  })

  test('password visibility toggle works', async ({ page }) => {
    await page.goto('/login', { waitUntil: 'domcontentloaded' })

    const passwordInput = page.getByPlaceholder('密码', { exact: true })
    await expect(passwordInput).toHaveAttribute('type', 'password')

    await page.getByRole('button', { name: '显示密码' }).click()
    await expect(passwordInput).toHaveAttribute('type', 'text')
  })

  test('protected routes (/admin/config) redirect to /login', async ({ page }) => {
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })

    await expect(page).toHaveURL(/\/login\?redirect=/)
  })

  test('protected /password page redirects to /login without auth', async ({ page }) => {
    await page.goto('/password', { waitUntil: 'domcontentloaded' })

    await expect(page).toHaveURL(/\/login\?redirect=/)
  })
})
