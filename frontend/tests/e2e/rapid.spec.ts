import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

const TASKS = [
  {
    task_id: 'task-running',
    batch_id: null,
    parent_task_id: null,
    source_type: 'share_url',
    provider: '115',
    source_identity: 'share-running',
    source_path: '/movies/Running.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'rapiding',
    transfer_mode: 'rapid_upload',
    material_mode: null,
    source_stage: null,
    progress_bytes: 512,
    total_bytes: 1024,
    error_code: null,
    error_message: null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:01:00Z',
  },
  {
    task_id: 'task-failed',
    batch_id: 'batch-1',
    parent_task_id: null,
    source_type: 'share_url',
    provider: '115',
    source_identity: 'share-failed',
    source_path: '/movies/Failed.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'failed',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 0,
    error_code: 'E_TEST',
    error_message: 'mock failed',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:02:00Z',
  },
  {
    task_id: 'task-success',
    batch_id: null,
    parent_task_id: null,
    source_type: 'share_url',
    provider: '115',
    source_identity: 'share-success',
    source_path: '/movies/Success.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'success',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 1024,
    total_bytes: 1024,
    error_code: null,
    error_message: null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:03:00Z',
  },
]

test.describe('admin_rapid 业务流程', () => {
  test('筛选、详情抽屉、重试与取消按钮可操作', async ({ page }) => {
    await authAndMock(page)

    const retryCalls: string[] = []
    const cancelCalls: string[] = []
    const listStatuses: Array<string | null> = []

    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      const url = new URL(req.url())
      const method = req.method()
      const matchTask = req
        .url()
        .match(/\/api\/netdisk-rapid\/tasks\/([^/?]+)(?:\/(retry|cancel))?$/)
      if (method === 'GET' && !matchTask) {
        const status = url.searchParams.get('status')
        listStatuses.push(status)
        const items = status === 'failed' ? TASKS.filter((t) => t.status === 'failed') : TASKS
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { items, next_cursor: null } }),
        })
      }
      if (matchTask) {
        const [, encodedTaskId, action] = matchTask
        const taskId = decodeURIComponent(encodedTaskId)
        const task = TASKS.find((t) => t.task_id === taskId) ?? TASKS[0]
        if (method === 'GET' && !action) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
              success: true,
              data: { ...task, status: taskId === 'task-failed' ? 'rapiding' : task.status },
            }),
          })
        }
        if (method === 'POST' && action === 'retry') {
          retryCalls.push(taskId)
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ success: true, data: { task_id: taskId } }),
          })
        }
        if (method === 'POST' && action === 'cancel') {
          cancelCalls.push(taskId)
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ success: true, data: { ...task, status: 'cancelled' } }),
          })
        }
      }
      return route.fallback()
    })

    await page.route('**/api/netdisk-rapid/batches/batch-1', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            batch_id: 'batch-1',
            total_count: 1,
            success_count: 0,
            failed_count: 1,
            skipped_count: 0,
            running_count: 0,
            discovered_count: 1,
          },
        }),
      })
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 2, name: '秒传任务' })).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('.rapid-task-card')).toHaveCount(3, { timeout: 5_000 })

    await page.getByRole('tab', { name: /失败/ }).click()
    await expect.poll(() => listStatuses.at(-1), { timeout: 5_000 }).toBe('failed')
    await expect(page.locator('.rapid-task-card')).toHaveCount(1)
    await expect(page.locator('.rapid-task-card')).toContainText('Failed.mkv')

    await page
      .locator('.rapid-task-card', { hasText: 'Failed.mkv' })
      .getByRole('button', { name: '详情', exact: true })
      .click()
    const drawer = page.locator('.dedup-drawer.open')
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('任务 ID')
    await expect(drawer).toContainText('task-failed')
    await expect(drawer).toContainText('所属批量 · batch-1')

    await drawer.getByRole('button', { name: '重试任务', exact: true }).click()
    await expect.poll(() => retryCalls, { timeout: 5_000 }).toContain('task-failed')
    await expect(page.getByText('已重新发起任务')).toBeVisible({ timeout: 5_000 })

    await drawer
      .locator('.dedup-drawer-footer')
      .getByRole('button', { name: '关闭', exact: true })
      .click()
    await expect(drawer).not.toBeVisible()

    await page.getByRole('tab', { name: /全部/ }).click()
    await expect(page.locator('.rapid-task-card')).toHaveCount(3, { timeout: 5_000 })
    await page
      .locator('.rapid-task-card', { hasText: 'Running.mkv' })
      .getByRole('button', { name: '取消', exact: true })
      .click()
    await expect.poll(() => cancelCalls, { timeout: 5_000 }).toContain('task-running')
    await expect(page.getByText('已请求取消')).toBeVisible({ timeout: 5_000 })
  })
})
