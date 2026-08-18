import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_dedup 业务流程', () => {
  test('扫描触发：点击 CTA → POST /dedup/scan/start 拦截校验 target', async ({ page }) => {
    await authAndMock(page)

    let startPayload: unknown = null
    await page.route('**/dedup/scan/start', async (route) => {
      if (route.request().method() === 'POST') {
        startPayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { task_id: 'test-task-1', status: 'queued', target: '115' },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/dedup', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.media-tabs-primary')).toBeVisible({ timeout: 10_000 })

    // 打开 hero-cta 的 popover（split 按钮），选择 115 目标行即触发 startScan('115')
    await page.locator('.hero-cta-split').click()
    await page.locator('.hero-cta-target-row[data-target="115"]').click()

    await expect.poll(() => startPayload, { timeout: 5_000 }).not.toBeNull()
    expect(startPayload).toMatchObject({ target: '115' })

    // toast: 扫描已启动
    await expect(page.getByText('扫描已启动')).toBeVisible({ timeout: 5_000 })
  })

  test('重复组页滚到底部时不额外引入整屏空白滚动', async ({ page }) => {
    await authAndMock(page)

    const groups = Array.from({ length: 24 }, (_, i) => ({
      group_id: `group-${i + 1}`,
      file_count: 3,
      total_size: 3_000_000 + i * 10,
      reclaimable_size: 1_000_000 + i * 5,
      match_type: i % 2 === 0 ? 'exact' : 'similarity',
      media_title: `Duplicate Movie ${i + 1}`,
    }))

    await page.route('**/admin/api/dedup/groups**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            groups,
            total_count: groups.length,
            page: 1,
            page_size: 50,
          },
        }),
      })
    })

    await page.goto('/admin/dedup', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.dedup-group-card')).toHaveCount(groups.length, { timeout: 10_000 })

    await page.evaluate(() => {
      window.scrollTo(0, document.body.scrollHeight)
    })
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())))

    const bottomGap = await page.evaluate(() => {
      const pager = document.querySelector('#groupGridPager') as HTMLElement | null
      if (!pager) return Number.NaN
      return Math.round(window.innerHeight - pager.getBoundingClientRect().bottom)
    })

    expect(bottomGap).toBeLessThanOrEqual(80)
    expect(
      await page.evaluate(() => getComputedStyle(document.documentElement).overscrollBehaviorY),
    ).toBe('none')

    const beforeWheel = await page.evaluate(() => window.scrollY)
    await page.mouse.move(400, 400)
    await page.mouse.wheel(0, 2_000)
    await page.waitForTimeout(100)
    expect(await page.evaluate(() => window.scrollY)).toBe(beforeWheel)
  })

  test('监控页：状态卡 + 刷新触发 GET /dedup/monitor/* 重新拉取', async ({ page }) => {
    await authAndMock(page)

    const counts = { config: 0, logs: 0 }
    page.on('request', (req) => {
      const u = req.url()
      if (u.includes('/dedup/monitor/config')) counts.config++
      else if (u.includes('/dedup/monitor/logs')) counts.logs++
    })

    await page.goto('/admin/dedup/monitor', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.media-tabs-primary')).toBeVisible({ timeout: 10_000 })

    // 等到初次加载完成（config + logs 各至少 1 次）
    await expect
      .poll(() => Math.min(counts.config, counts.logs), { timeout: 10_000 })
      .toBeGreaterThanOrEqual(1)

    const before = { ...counts }
    // MonitorPage 内 dedup-card-actions 里的 #monitorRefresh 按钮
    await page.locator('#monitorRefresh').click()

    // 刷新只重新拉 logs（不重拉 config）
    await expect.poll(() => counts.logs - before.logs, { timeout: 5_000 }).toBeGreaterThanOrEqual(1)
  })
})
