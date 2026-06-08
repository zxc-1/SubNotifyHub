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
    await expect(page.getByRole('heading', { level: 1, name: '媒体管理' })).toBeVisible({
      timeout: 10_000,
    })

    // 打开 hero-cta 的 popover（split 按钮），选择 115 目标行即触发 startScan('115')
    await page.locator('.hero-cta-split').click()
    await page.locator('.hero-cta-target-row[data-target="115"]').click()

    await expect.poll(() => startPayload, { timeout: 5_000 }).not.toBeNull()
    expect(startPayload).toMatchObject({ target: '115' })

    // toast: 扫描已启动
    await expect(page.getByText('扫描已启动')).toBeVisible({ timeout: 5_000 })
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
    await expect(page.getByRole('heading', { level: 1, name: '媒体管理' })).toBeVisible({
      timeout: 10_000,
    })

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

  test('设置页保存：修改 enabled → 点保存配置 → PUT /dedup/schedule/config 拦截校验 body', async ({
    page,
  }) => {
    await authAndMock(page)

    let savedPayload: unknown = null
    await page.route('**/dedup/schedule/config', async (route) => {
      if (route.request().method() === 'PUT') {
        savedPayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { ok: true } }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/dedup/settings', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '媒体管理' })).toBeVisible({
      timeout: 10_000,
    })

    // ScheduleCard 区块标题 = 定时任务，找到该卡片的 "启用定时扫描" checkbox
    const scheduleCard = page.locator('.schedule-card')
    await scheduleCard.locator('#sc-enabled').check()

    // 保存按钮触发 PUT
    await scheduleCard.getByRole('button', { name: '保存配置' }).click()

    await expect.poll(() => savedPayload, { timeout: 5_000 }).not.toBeNull()
    expect(savedPayload).toMatchObject({ enabled: true })

    await expect(page.getByText('定时配置已保存')).toBeVisible({ timeout: 5_000 })
  })
})
