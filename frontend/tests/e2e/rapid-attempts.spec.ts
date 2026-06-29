import { expect, test } from '@playwright/test'
import { authAndMock } from './helpers'

const TASK = {
  task_id: 'task-failed',
  batch_id: null,
  parent_task_id: null,
  source_type: 'openlist_path',
  provider: 'openlist',
  source_identity: 'source:task-failed',
  source_path: '/movies/Failed.mkv',
  target_type: '115_normal',
  target_cid: '0',
  status: 'failed',
  transfer_mode: null,
  material_mode: null,
  source_stage: null,
  progress_bytes: 0,
  total_bytes: 0,
  error_code: 'TARGET_RAPID_MISS',
  error_message: 'mock failed',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:02:00Z',
}

const ATTEMPTS = [
  {
    transfer_mode: 'target_hash_rapid',
    phase: 'target_rapid_init',
    material_mode: 'strict_rapid',
    source_stage: 'openlist',
    reason: 'openlist.sha1',
    error_code: 'TARGET_RAPID_MISS',
    error_message: 'rapid miss',
    run_no: 1,
    created_at: '2026-01-01T00:01:30Z',
  },
]

test.describe('admin_rapid 任务尝试轨迹', () => {
  test('详情抽屉展示秒传尝试阶段', async ({ page }) => {
    await authAndMock(page)

    await page.route('**/api/netdisk-rapid/tasks/task-failed/attempts', async (route) => {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items: ATTEMPTS } }),
      })
    })

    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      if (req.url().includes('/attempts')) return route.fallback()
      const matchTask = req.url().match(/\/api\/netdisk-rapid\/tasks\/([^/?]+)$/)
      if (req.method() === 'GET' && matchTask) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: TASK }),
        })
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { items: [TASK], next_cursor: null } }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.rapid-task-card')).toHaveCount(1, { timeout: 10_000 })

    await page
      .locator('.rapid-task-card', { hasText: 'Failed.mkv' })
      .getByRole('button', { name: '详情', exact: true })
      .click()
    const drawer = page.locator('.dedup-drawer.open')
    await expect(drawer).toBeVisible()

    await expect(drawer.getByText('尝试轨迹')).toBeVisible({ timeout: 5_000 })
    await expect(drawer).toContainText('target_rapid_init')
    await expect(drawer).toContainText('TARGET_RAPID_MISS')
  })
})
