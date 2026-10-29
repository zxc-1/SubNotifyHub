import { test, expect } from '@playwright/test'

// 拦截所有 /admin/api/* GET，返回空成功 envelope，使 Dashboard 渲染时
// 各 store 的 load 调用不会卡在 pending。
async function mockAdminApi(page: import('@playwright/test').Page) {
  await page.route('**/admin/api/**', async (route) => {
    const method = route.request().method()
    if (method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, data: {} }),
      })
    } else {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true }),
      })
    }
  })
  // 登录后外壳挂上导入浮岛会拉 import/jobs/active；不 mock 会经 preview 代理打到本机后端，401 后被登出。
  await page.route('**/admin/crawler/api/import/jobs/active', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true, data: { active: false, job: null } }),
    }),
  )
}

test.describe('Login flow', () => {
  test('successful login redirects to /dashboard', async ({ page }) => {
    await mockAdminApi(page)

    await page.route('**/admin/login', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, must_change_password: false }),
      })
    })

    await page.goto('/login', { waitUntil: 'domcontentloaded' })
    await page.getByPlaceholder('用户名').fill('admin')
    await page.getByPlaceholder('密码', { exact: true }).fill('admin')
    await page.getByRole('button', { name: '进入控制台' }).click()

    await expect(page).toHaveURL(/\/dashboard/)
  })

  test('must_change_password forces /password?must=1', async ({ page }) => {
    await mockAdminApi(page)

    await page.route('**/admin/login', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, must_change_password: true }),
      })
    })

    await page.goto('/login', { waitUntil: 'domcontentloaded' })
    await page.getByPlaceholder('用户名').fill('admin')
    await page.getByPlaceholder('密码', { exact: true }).fill('admin')
    await page.getByRole('button', { name: '进入控制台' }).click()

    await expect(page).toHaveURL(/\/password\?must=1/)
  })

  test('login error shows server message', async ({ page }) => {
    await page.route('**/admin/login', async (route) => {
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: '用户名或密码错误' }),
      })
    })

    await page.goto('/login', { waitUntil: 'domcontentloaded' })
    await page.getByPlaceholder('用户名').fill('admin')
    await page.getByPlaceholder('密码', { exact: true }).fill('wrong')
    await page.getByRole('button', { name: '进入控制台' }).click()

    await expect(page.getByText('用户名或密码错误')).toBeVisible()
    await expect(page).toHaveURL(/\/login/)
  })
})
