import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_config 深度交互', () => {
  test('115 扫码成功自动填 Cookie，HDHive 账号增删改和立即签到可写入', async ({ page }) => {
    await authAndMock(page)

    let qrStartPayload: unknown = null
    let savedConfig: unknown = null
    const checkinPayloads: unknown[] = []

    await page.route('**/admin/api/config/get', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            config: {
              settings: { emby_base_url: '', emby_api_key: '', tmdb_api_key: '' },
              telegram: {},
              cloud115: {
                cookie: '',
                qr_app: 'web',
                dup_mode: '',
                dup_window: 30,
                health_enabled: true,
                poll_on_submit: true,
              },
              hdhive: {
                checkin_enabled: true,
                checkin_schedule_mode: 'random',
                checkin_random_window_start: '08:00',
                checkin_random_window_end: '22:00',
                hdhive_accounts: [{ username: 'alice', remark: '主号', has_password: true }],
              },
              forward: {},
              notifier: {},
            },
          },
        }),
      })
    })
    await page.route('**/admin/api/config/cloud115/qrcode/start', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      qrStartPayload = JSON.parse(route.request().postData() ?? '{}')
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { qid: 'qid-1', qtoken: 'token-1', png_base64: 'iVBORw0KGgo=' },
        }),
      })
    })
    await page.route('**/admin/api/config/cloud115/qrcode/poll**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { status: 2, cookie: 'UID=from-qr', detail: 'ok' },
        }),
      })
    })
    await page.route('**/admin/api/hdhive/checkin/run', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      const payload = JSON.parse(route.request().postData() ?? '{}')
      checkinPayloads.push(payload)
      const username = payload.username || 'alice'
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            results: [
              { username, ok: true, kind: 'success', message: 'ok', ts: '2026-06-06T01:00:00Z' },
            ],
          },
        }),
      })
    })
    await page.route('**/admin/api/config/save', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      savedConfig = JSON.parse(route.request().postData() ?? '{}')
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: {} }),
      })
    })

    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })

    await page.locator('.service-card[data-service="cloud115"]').click()
    const qrPollResponse = page.waitForResponse(
      (response) =>
        response.url().includes('/admin/api/config/cloud115/qrcode/poll') &&
        response.request().method() === 'GET',
    )
    await page.locator('[data-action="show-qr-login"]').click()
    await expect(page.getByRole('heading', { name: '115 扫码登录' })).toBeVisible()
    await expect.poll(() => qrStartPayload, { timeout: 5_000 }).toMatchObject({ app: 'web' })
    await expect(page.locator('#cloud115QrModal')).toContainText('请使用 115 App 扫码')
    await qrPollResponse
    await expect(page.getByText('扫码成功，Cookie 已填入')).toBeVisible({ timeout: 5_000 })
    await expect(page.locator('#cloud115_cookie')).toHaveValue('UID=from-qr')

    await page.locator('.service-card[data-service="hdhive"]').click()
    await expect(page.locator('#hdhiveAccountsGrid')).toContainText('alice')
    await page.locator('[data-action="hdhive-run-checkin-one"][data-username="alice"]').click()
    await expect
      .poll(() => checkinPayloads.at(-1), { timeout: 5_000 })
      .toMatchObject({ username: 'alice' })
    await expect(page.getByText(/账号 alice：签到成功/)).toBeVisible({ timeout: 5_000 })

    await page.locator('[data-action="hdhive-open-add-account"]').click()
    await expect(page.getByRole('heading', { name: '新增账号' })).toBeVisible()
    await page.locator('#hdhiveAccountUsername').fill('bob')
    await page.locator('#hdhiveAccountPassword').fill('secret')
    await page.locator('#hdhiveAccountRemark').fill('备号')
    await page
      .locator('#hdhiveAccountModal')
      .getByRole('button', { name: '保存', exact: true })
      .click()
    await expect(page.getByText('已更新账号列表')).toBeVisible({ timeout: 5_000 })
    await expect(page.locator('#hdhiveAccountsGrid')).toContainText('bob')

    await page.locator('[data-action="hdhive-open-edit-account"][data-username="bob"]').click()
    await expect(page.getByRole('heading', { name: '编辑账号' })).toBeVisible()
    await page.locator('#hdhiveAccountRemark').fill('备号2')
    await page
      .locator('#hdhiveAccountModal')
      .getByRole('button', { name: '保存', exact: true })
      .click()
    await expect(page.locator('.hdhive-acc[data-username="bob"]')).toContainText('备号2')

    await page.locator('[data-action="hdhive-delete-account"][data-username="bob"]').click()
    await expect(page.getByRole('heading', { name: '删除 HDHive 账号' })).toBeVisible()
    await page
      .getByRole('dialog')
      .filter({ hasText: '删除 HDHive 账号' })
      .getByRole('button', { name: '删除', exact: true })
      .click()
    await expect(page.locator('.hdhive-acc[data-username="bob"]')).toHaveCount(0)

    // hero 应用变更已删；保存统一走 DirtyDock → DiffModal 预览 → 确认。
    await page.locator('#dirtyDock [data-action="save-config"]').click()
    await expect(page.getByRole('heading', { name: '未保存的变更' })).toBeVisible()
    await page.locator('#btnDiffApply').click()
    await expect
      .poll(() => savedConfig, { timeout: 5_000 })
      .toMatchObject({
        cloud115: { cookie: 'UID=from-qr' },
        hdhive: {
          hdhive_accounts: [
            {
              username: 'alice',
              remark: '主号',
              has_password: true,
              last_checkin: { kind: 'success' },
            },
          ],
        },
      })
    await expect(page.getByText(/已保存/)).toBeVisible({ timeout: 5_000 })
  })
})
