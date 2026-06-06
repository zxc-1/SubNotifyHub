import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('mobile viewport smoke', () => {

  test('TopBar mobile drawer opens, navigates, and closes overlay', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    const nav = page.locator('#mainNav')
    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })
    await expect(nav).not.toHaveClass(/open/)

    await page.getByRole('button', { name: '切换导航菜单' }).click()
    await expect(nav).toHaveClass(/open/)
    await page.locator('#mainNav a[href="/admin/config"]').click()

    await expect(page).toHaveURL(/\/admin\/config/)
    await expect(nav).not.toHaveClass(/open/)
    await expect(page.getByRole('heading', { level: 1, name: '集成总线' })).toBeVisible({
      timeout: 10_000,
    })
  })

  test('Rapid task list and Dedup settings remain operable on narrow screens', async ({ page }) => {
    await authAndMock(page)
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: Array.from({ length: 40 }, (_, i) => ({
              task_id: `task-${i}`,
              batch_id: null,
              parent_task_id: null,
              source_type: 'share_url',
              provider: '115',
              source_identity: `share-${i}`,
              source_path: `/mobile/${i}.mkv`,
              target_type: '115_normal',
              target_cid: '0',
              status: i % 3 === 0 ? 'rapiding' : 'success',
              transfer_mode: null,
              material_mode: null,
              source_stage: null,
              progress_bytes: i * 10,
              total_bytes: 1000,
              error_code: null,
              error_message: null,
              created_at: '2026-01-01T00:00:00Z',
              updated_at: '2026-01-01T00:00:00Z',
            })),
            next_cursor: null,
          },
        }),
      })
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 2, name: '秒传任务' })).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('.rapid-task-list-virtual')).toBeVisible()
    const renderedCards = await page.locator('.rapid-task-card').count()
    expect(renderedCards).toBeGreaterThan(0)
    expect(renderedCards).toBeLessThan(40)

    await page.goto('/admin/dedup/settings', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '媒体管理' })).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('#ops-wrap')).toBeVisible()
    await expect(page.locator('#pd-wrap')).toBeVisible()
  })

  test('Config rail and form remain reachable on narrow screens', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('heading', { level: 1, name: '集成总线' })).toBeVisible({
      timeout: 10_000,
    })

    await expect(page.locator('.service-rail')).toBeVisible()
    await expect(page.locator('#workspace')).toBeVisible()
    await expect(page.locator('#settings_emby_base_url')).toBeVisible()

    const railBox = await page.locator('.service-rail').boundingBox()
    const workspaceBox = await page.locator('#workspace').boundingBox()
    expect(railBox).not.toBeNull()
    expect(workspaceBox).not.toBeNull()
    expect((workspaceBox?.y ?? 0)).toBeGreaterThan((railBox?.y ?? 0))
  })
})
