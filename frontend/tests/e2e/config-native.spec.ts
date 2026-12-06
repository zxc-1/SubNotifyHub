import { expect, test, type Page } from '@playwright/test'
import { authAndMock } from './helpers'
import { mockConfigNative } from './config-native-helpers'

// 配置页面板里的原生卡片（原生媒体前端 P2b）：原生媒体后端可用时 Emby、115、秒传、通知器、
// HDHive 各多一张卡片，各自保存；Forward / Rex 写明改用管理员账号登录。后端没部署原生媒体
// （/api/media 一律 404，authAndMock 的默认）时配置页和原来一样。

const PANELS = ['emby', 'cloud115', 'rapid', 'notifier', 'hdhive'] as const

async function openPanel(page: Page, id: string) {
  await page.locator(`button.service-card[data-service="${id}"]`).click()
  await expect(page.locator(`article[data-panel="${id}"]`)).toBeVisible()
}

test('原生媒体后端没部署：各面板没有原生卡片，Forward 照旧连 MediaHelp', async ({ page }) => {
  await authAndMock(page)
  await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })
  for (const id of PANELS) {
    await openPanel(page, id)
    await expect(page.locator(`article[data-panel="${id}"] .native-card`)).toHaveCount(0)
  }
  await openPanel(page, 'forward')
  const forward = page.locator('article[data-panel="forward"]')
  await expect(forward.locator('[data-role="native-mode"]')).toHaveCount(0)
  await expect(forward.getByRole('button', { name: '测试 MediaHelp' })).toBeVisible()
})

test('原生媒体后端可用：各面板多一张原生卡片，Forward 写明改用管理员账号登录', async ({ page }) => {
  await authAndMock(page)
  await mockConfigNative(page)
  await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })

  await openPanel(page, 'emby')
  await expect(page.locator('[data-panel="emby"] .native-card h3')).toBeVisible()
  await openPanel(page, 'cloud115')
  await expect(page.locator('[data-panel="cloud115"] [data-account="binding_115"]')).toBeVisible()
  await openPanel(page, 'rapid')
  await expect(page.locator('[data-panel="rapid"] [data-account="bquark"]')).toBeVisible()
  await openPanel(page, 'notifier')
  await expect(
    page.locator('[data-panel="notifier"] .native-card [data-action="test"]'),
  ).toBeVisible()
  await openPanel(page, 'hdhive')
  const search = page.locator('[data-panel="hdhive"] [data-role="re0-native"]')
  await expect(search.locator('.native-card h3')).toHaveText([
    '原生订阅搜 HDHive',
    'HDHive 官方接口授权',
  ])
  await expect(search.locator('[data-role="re0-status"]')).toContainText('现在走网页，可以搜')
  // 两张卡片上下排，中间留出和签到账号卡片一样的间距，不贴在一起
  const gap = await search.evaluate((el) => {
    const [a, b] = [...el.querySelectorAll(':scope > .native-card')].map((c) =>
      c.getBoundingClientRect(),
    )
    return Math.round(b.top - a.bottom)
  })
  expect(gap).toBe(12)
  await expect(search.locator('[data-role="unverified"]')).toContainText(
    '官方接口要等以后的版本才能授权',
  )

  await openPanel(page, 'forward')
  const forward = page.locator('article[data-panel="forward"]')
  await expect(forward.locator('[data-role="native-mode"]')).toContainText('本项目的管理员账号登录')
  await expect(forward.locator('[data-role="native-upstream"]')).toContainText('原生媒体后端')
  await expect(forward.getByRole('button', { name: '测试 MediaHelp' })).toHaveCount(0)
})

test('HDHive 订阅搜索：改成 Telegram Bot 并填 Bot 用户名，保存交 search.re0', async ({ page }) => {
  await authAndMock(page)
  const media = await mockConfigNative(page)
  await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })
  await openPanel(page, 'hdhive')
  const card = page.locator('[data-role="re0-native"] .native-card').first()
  await card
    .locator('[data-field="native-re0-mode"] [role="radio"]', { hasText: 'Telegram Bot' })
    .click()
  await card.locator('#native-re0-bot').fill('MyHiveBot')
  await card.locator('[data-action="save-search"]').click()
  await expect(page.getByText('已保存 HDHive 的搜索方式和解锁预算')).toBeVisible()
  expect(media.writes.filter((w) => w.path === '/config').map((w) => w.body)).toEqual([
    {
      expected_revision: 7,
      patch: { search: { re0: { access_mode: 'telegram_bot', bot_username: 'MyHiveBot' } } },
    },
  ])
  // 同一页的授权卡片跟着用新版本号
  await expect(page.locator('[data-role="re0-native"] .native-rev')).toHaveText([
    '配置版本 8',
    '配置版本 8',
  ])
})
