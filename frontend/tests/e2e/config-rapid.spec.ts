import { test, expect, type Page } from '@playwright/test'
import { authAndMock } from './helpers'

// 配置页 Rapid 转存：来源卡片 → 凭据抽屉 → 只写入保存 → 状态刷新；115 目标未就绪时跳 115 配置。
const SOURCES = [
  {
    provider: 'quark_share',
    provider_id: 'quark',
    label: '夸克',
    fields: ['cookie', 'temp_dir_id'],
  },
  { provider: 'uc_share', provider_id: 'uc', label: 'UC', fields: ['cookie', 'temp_dir_id'] },
  {
    provider: '123_share',
    provider_id: 'pan123',
    label: '123云盘',
    fields: ['access_token', 'auth_protocol'],
  },
]

async function mockRapid(page: Page, opts: { cookie?: string; configured?: string[] } = {}) {
  const configured = new Set(opts.configured ?? ['quark'])
  const puts: Array<{ id: string; body: unknown }> = []
  const envelope = (data: unknown) => ({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, data }),
  })

  // 后注册者优先：覆盖 authAndMock 的默认 config/get 与 capabilities。
  await page.route('**/admin/api/config/get**', (route) =>
    route.fulfill(
      envelope({
        config: {
          settings: {},
          telegram: {},
          cloud115: {
            cookie: opts.cookie ?? 'UID=1****abcd',
            rapid_batch_max_concurrency: 2,
            rapid_temp_resource_ttl_seconds: 3600,
            rapid_cleanup_batch_size: 20,
          },
          hdhive: {},
          forward: {},
          notifier: {},
        },
      }),
    ),
  )
  await page.route('**/api/netdisk-rapid/capabilities**', (route) =>
    route.fulfill(
      envelope({
        mode: 'native',
        checked_at: '2026-01-01T00:00:00Z',
        providers: SOURCES.map((s) => ({ ...s, configured: configured.has(s.provider_id) })),
      }),
    ),
  )
  await page.route('**/api/netdisk-rapid/sources/*', (route) => {
    if (route.request().method() !== 'PUT') return route.fallback()
    const id = decodeURIComponent(route.request().url().split('/sources/')[1].split('?')[0])
    puts.push({ id, body: route.request().postDataJSON() })
    configured.add(id)
    return route.fulfill(envelope({ provider_id: id, configured: true, revision: 2 }))
  })
  return { puts }
}

async function openRapid(page: Page) {
  await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
  await page.locator('.service-card[data-service="rapid"]').click()
  await expect(page.locator('.rapid-source-card')).toHaveCount(SOURCES.length, { timeout: 10_000 })
}

test.describe('配置 · Rapid 转存', () => {
  test('点击来源卡片打开凭据抽屉；只提交本次填写的字段，保存后卡片与计数刷新', async ({ page }) => {
    await authAndMock(page)
    const { puts } = await mockRapid(page)
    await openRapid(page)

    await expect(page.locator('.rapid-flow-value').first()).toHaveText('1')
    await page.getByRole('button', { name: '配置 UC 来源凭据（未配置）' }).click()

    const drawer = page.getByRole('dialog', { name: 'UC', exact: true })
    await expect(drawer).toBeVisible()
    const save = drawer.getByRole('button', { name: '保存凭据' })
    await expect(save).toBeDisabled()

    const cookie = drawer.getByLabel('账号 Cookie', { exact: true })
    await expect(cookie).toHaveAttribute('type', 'password')
    await cookie.fill('uc-cookie-value')
    await save.click()

    await expect(drawer).toBeHidden()
    expect(puts).toEqual([{ id: 'uc', body: { values: { cookie: 'uc-cookie-value' } } }])
    await expect(page.getByText('UC · 凭据已保存')).toBeVisible()
    await expect(page.locator('.rapid-source-card[data-provider="uc"]')).toHaveAttribute(
      'data-tone',
      'saved',
    )
    await expect(page.locator('.rapid-flow-value').first()).toHaveText('2')
  })

  test('115 Cookie 未配置时目标节点告警，并可直接跳到 115 网盘配置', async ({ page }) => {
    await authAndMock(page)
    await mockRapid(page, { cookie: '' })
    await openRapid(page)

    const target = page.locator('.rapid-flow-node[data-step="target"]')
    await expect(target).toHaveAttribute('data-tone', 'warn')
    await expect(target).toContainText('未配置 Cookie')
    await target.getByRole('button', { name: '去配置 115 网盘' }).click()
    await expect(page.locator('[data-panel="cloud115"]')).toBeVisible()
  })

  test('320 超窄屏下 Rapid 配置页不横向溢出', async ({ page }) => {
    await authAndMock(page)
    await mockRapid(page)
    await page.setViewportSize({ width: 320, height: 640 })
    await openRapid(page)

    await expect
      .poll(() =>
        page.evaluate(() => {
          const doc = document.documentElement
          return Math.max(doc.scrollWidth, document.body.scrollWidth) - doc.clientWidth
        }),
      )
      .toBeLessThanOrEqual(1)
  })
})
