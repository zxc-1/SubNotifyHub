import { test, expect, type Page } from '@playwright/test'

// 未 mock 的 /admin/session 会经 preview 代理打到本机开发后端；后端 --reload 重启期间请求挂起，
// 守卫等不到 401 就不跳登录页（本地偶发超时，CI 没有后端不复现）。未登录场景一律在这里给 401。
async function mockUnauthenticatedSession(page: Page): Promise<void> {
  await page.route('**/admin/session', (route) =>
    route.fulfill({
      status: 401,
      contentType: 'application/json',
      body: JSON.stringify({ success: false, error: { message: 'login_required' } }),
    }),
  )
}

test.describe('SPA smoke', () => {
  test('root path redirects unauthenticated users to /login', async ({ page }) => {
    let protectedBackgroundRequests = 0
    await page.route('**/admin/session', (route) =>
      route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ success: false, error: { message: 'login_required' } }),
      }),
    )
    await page.route('**/admin/api/dashboard/home', (route) => {
      protectedBackgroundRequests += 1
      return route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ success: false, error: { message: 'login_required' } }),
      })
    })
    await page.route(/\/assets\/LoginPage-[^/]+\.js$/, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 250))
      await route.continue()
    })

    await page.goto('/', { waitUntil: 'domcontentloaded' })

    await expect(page).toHaveURL(/\/login\?redirect=%?2?[fF]?\/?dashboard/)
    await expect(page).toHaveTitle('SubNotifyHub')
    expect(protectedBackgroundRequests).toBe(0)
  })

  test('login page does not call protected crawler APIs', async ({ page }) => {
    // 导入进度浮岛曾全局挂载：未登录打开登录页就请求 import/jobs/active，必然 401 + 控制台报错。
    const crawlerRequests: string[] = []
    await mockUnauthenticatedSession(page)
    await page.route('**/admin/crawler/api/**', (route) => {
      crawlerRequests.push(new URL(route.request().url()).pathname)
      return route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ success: false, error: { message: 'login_required' } }),
      })
    })

    await page.goto('/login', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('dialog', { name: '管理员登录' })).toBeVisible()
    // 浮岛在 onMounted 里发请求；留一点余量，确认登录页渲染完后也没有补发。
    await page.waitForTimeout(500)

    expect(crawlerRequests).toEqual([])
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
    await mockUnauthenticatedSession(page)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })

    await expect(page).toHaveURL(/\/login\?redirect=/)
  })

  test('protected /password page redirects to /login without auth', async ({ page }) => {
    await mockUnauthenticatedSession(page)
    await page.goto('/password', { waitUntil: 'domcontentloaded' })

    await expect(page).toHaveURL(/\/login\?redirect=/)
  })
})
