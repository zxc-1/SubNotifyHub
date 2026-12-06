import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'
import { mockNativeMedia } from './media-helpers'
import { mockSubscriptions } from './subscription-helpers'

// 顶栏和媒体页头按原生媒体后端能力表切换：没部署（/api/media 404）时和现在完全一样。

test.describe('原生媒体后端的导航开关', () => {
  test('后端没有原生接口时，顶栏和媒体页头保持原样', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/dedup', { waitUntil: 'domcontentloaded' })
    const nav = page.locator('#mainNav')
    await expect(nav.locator('a')).toHaveText(['首页', '媒体管理', 'NSFW', '配置'])
    await expect(page.locator('.media-tabs-primary a')).toHaveText([
      '重复清理',
      '入库监控',
      '热榜订阅',
      /秒传任务/,
    ])
  })

  test('原生可用时顶栏拆成「媒体 / 任务」，任务组带二级分段', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    const nav = page.locator('#mainNav')
    // 夹具的 /health 有 1 个执行中的任务：「任务」亮进行中小圆点，读屏多念一句
    await expect(nav.locator('a')).toHaveText([
      '首页',
      '媒体',
      /^任务\s*有进行中的任务$/,
      'NSFW',
      '配置',
    ])
    await expect(nav.locator('a .nav-live')).toHaveCount(1)
    await expect(nav.getByRole('link', { name: /^任务/ }).locator('.nav-live')).toBeVisible()

    await nav.getByRole('link', { name: /^任务/ }).click()
    await expect(page).toHaveURL(/\/admin\/tasks$/)
    await expect(page.locator('.media-tabs-primary a')).toHaveText([/任务中心/, /秒传/])
    await expect(page.locator('.media-subnav a')).toHaveText(['调度台', '投递记录', '设置'])

    await page.locator('.media-subnav').getByRole('link', { name: '投递记录' }).click()
    await expect(page).toHaveURL(/\/admin\/tasks\/deliveries$/)
    await expect(page.getByText('没有符合条件的投递记录')).toBeVisible()
  })

  test('原生订阅可用时「媒体」进订阅页，媒体组第一个就是「订阅」', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page)
    await mockSubscriptions(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    const media = page.locator('#mainNav').getByRole('link', { name: '媒体', exact: true })
    await expect(media).toHaveAttribute('href', '/admin/subscriptions')
    await media.click()
    await expect(page).toHaveURL(/\/admin\/subscriptions$/)
    // 夹具的能力表里 STRM 也可用：订阅后面跟着「STRM」
    await expect(page.locator('.media-tabs-primary a')).toHaveText([
      '订阅',
      'STRM',
      '榜单',
      '重复清理',
      '入库监控',
    ])
    await expect(page.locator('.media-tabs-primary [aria-current="page"]')).toHaveText('订阅')
    await expect(page.locator('[data-test="empty"]')).toBeVisible()
  })

  test('首页服务卡多一张「媒体后端」，点进任务中心', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    const card = page.locator('[data-test="media-backend-card"]')
    await expect(card).toContainText('媒体后端')
    await card.click()
    await expect(page).toHaveURL(/\/admin\/tasks$/)
  })
})
