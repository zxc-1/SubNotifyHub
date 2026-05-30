import { test, expect } from '@playwright/test'

test.describe('SPA smoke', () => {
  test('root path redirects unauthenticated users to /login', async ({ page }) => {
    const responses: string[] = []
    page.on('response', (res) => {
      if (res.url().includes('/admin/api/')) responses.push(res.url())
    })

    await page.goto('/')

    await expect(page).toHaveURL(/\/login\?redirect=%?2?[fF]?\/?dashboard/)
    await expect(page).toHaveTitle('SubNotifyHub')
  })

  test('login page renders core form elements', async ({ page }) => {
    await page.goto('/login')

    await expect(page.getByRole('dialog', { name: '管理员登录' })).toBeVisible()
    await expect(page.getByPlaceholder('admin')).toBeVisible()
    await expect(page.getByPlaceholder('请输入密码')).toBeVisible()
    await expect(page.getByRole('button', { name: '登录', exact: true })).toBeVisible()
    await expect(page.getByRole('link', { name: '忘记/重置密码' })).toBeVisible()
  })

  test('password visibility toggle works', async ({ page }) => {
    await page.goto('/login')

    const passwordInput = page.getByPlaceholder('请输入密码')
    await expect(passwordInput).toHaveAttribute('type', 'password')

    await page.getByRole('button', { name: '显示密码' }).click()
    await expect(passwordInput).toHaveAttribute('type', 'text')
  })

  test('protected routes (/admin/config) redirect to /login', async ({ page }) => {
    await page.goto('/admin/config')

    await expect(page).toHaveURL(/\/login\?redirect=/)
  })

  test('public /password page is accessible without auth', async ({ page }) => {
    await page.goto('/password')

    await expect(page).toHaveURL(/\/password/)
  })
})
