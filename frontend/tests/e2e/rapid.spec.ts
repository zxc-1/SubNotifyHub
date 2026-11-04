import { test, expect } from '@playwright/test'
import { authAndMock, buttonsCoveredByToastClose, waitForEnterTransition } from './helpers'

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
  {
    task_id: 'task-delete-card',
    batch_id: null,
    parent_task_id: null,
    source_type: 'share_url',
    provider: 'quark_share',
    source_identity: 'share-delete-card',
    source_path: '/movies/DeleteCard.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'failed',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 0,
    error_code: 'E_DELETE_CARD',
    error_message: 'mock failed',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:04:00Z',
  },
  {
    task_id: 'task-delete-drawer',
    batch_id: null,
    parent_task_id: null,
    source_type: 'share_url',
    provider: 'quark_share',
    source_identity: 'share-delete-drawer',
    source_path: '/movies/DeleteDrawer.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'failed',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 0,
    error_code: 'E_DELETE_DRAWER',
    error_message: 'mock failed',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:05:00Z',
  },
]

test.describe('admin_rapid 业务流程', () => {
  test('筛选、详情抽屉、重试与取消按钮可操作', async ({ page }) => {
    await authAndMock(page)

    const retryCalls: string[] = []
    const cancelCalls: string[] = []
    const deleteCalls: string[] = []
    const deletedTaskIds = new Set<string>()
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
        const liveTasks = TASKS.filter((task) => !deletedTaskIds.has(task.task_id))
        const items =
          status === 'failed' ? liveTasks.filter((task) => task.status === 'failed') : liveTasks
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
        if (method === 'DELETE' && !action) {
          deleteCalls.push(taskId)
          deletedTaskIds.add(taskId)
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
              success: true,
              data: { task_id: taskId, deleted: true },
            }),
          })
        }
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

    // 媒体装饰：task-success 命中（SVG data URI 海报保证可加载），其余未命中走占位卡
    const POSTER_DATA_URI =
      'data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%222%22 height=%223%22%3E%3Crect width=%222%22 height=%223%22 fill=%22%23345%22/%3E%3C/svg%3E'
    await page.route('**/api/netdisk-rapid/media/resolve', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: {
              'task-success': {
                matched: true,
                kind: 'movie',
                title: '成功电影',
                year: 2024,
                rating: 8.0,
                poster_url: POSTER_DATA_URI,
                backdrop_url: null,
              },
              'task-running': {
                matched: false,
                kind: 'movie',
                title: 'Running',
                year: null,
                rating: null,
                poster_url: null,
                backdrop_url: null,
              },
            },
          },
        }),
      })
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.rapid-task-card')).toHaveCount(5, { timeout: 10_000 })

    // 媒体命中的卡片：主标题换成「标题 (年份)」+ 海报出图；未命中的显示占位卡
    const successCard = page.locator('.rapid-task-card', { hasText: 'Success.mkv' })
    await expect(successCard).toContainText('成功电影 (2024)', { timeout: 5_000 })
    await expect(successCard.locator('.rapid-poster img')).toBeVisible()
    await expect(
      page
        .locator('.rapid-task-card', { hasText: 'Running.mkv' })
        .locator('.rapid-poster-placeholder'),
    ).toBeVisible()

    await page.getByRole('tab', { name: /失败/ }).click()
    await expect.poll(() => listStatuses.at(-1), { timeout: 5_000 }).toBe('failed')
    await expect(page.locator('.rapid-task-card')).toHaveCount(3)

    const batchFailedCard = page.locator('.rapid-task-card', { hasText: 'Failed.mkv' })
    const cardDeleteTask = page.locator('.rapid-task-card', { hasText: 'DeleteCard.mkv' })
    const drawerDeleteTask = page.locator('.rapid-task-card', { hasText: 'DeleteDrawer.mkv' })
    await expect(batchFailedCard.getByRole('button', { name: '删除失败任务' })).toHaveCount(0)
    await expect(cardDeleteTask.getByRole('button', { name: '删除失败任务' })).toBeVisible()
    await expect(cardDeleteTask).toContainText('夸克')
    await expect(cardDeleteTask).not.toContainText('quark_share')

    await cardDeleteTask.getByRole('button', { name: '删除失败任务' }).click()
    await expect(page.getByText('只删除本地失败记录，不会删除网盘文件')).toBeVisible()
    await page.getByRole('button', { name: '删除记录', exact: true }).click()
    await expect.poll(() => deleteCalls, { timeout: 5_000 }).toContain('task-delete-card')
    await expect(cardDeleteTask).toHaveCount(0)
    await expect(page.locator('.drawer')).not.toBeVisible()

    await drawerDeleteTask.getByRole('button', { name: '详情', exact: true }).click()
    const drawer = page.locator('.drawer')
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('夸克')
    await expect(drawer).not.toContainText('quark_share')
    await drawer.getByRole('button', { name: '删除失败任务' }).click()
    await expect(page.getByText('只删除本地失败记录，不会删除网盘文件')).toBeVisible()
    await page.getByRole('button', { name: '删除记录', exact: true }).click()
    await expect.poll(() => deleteCalls, { timeout: 5_000 }).toContain('task-delete-drawer')
    await expect(drawer).not.toBeVisible()
    await expect(page.locator('.rapid-task-card')).toHaveCount(1)

    await page
      .locator('.rapid-task-card', { hasText: 'Failed.mkv' })
      .getByRole('button', { name: '详情', exact: true })
      .click()
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('当前结果')
    await expect(drawer.getByText('技术详情', { exact: true })).toHaveCount(0)
    await expect(drawer.getByText('task_id', { exact: true })).toHaveCount(0)
    await expect(drawer).toContainText('所属批量 · batch-1')

    await drawer.getByRole('button', { name: '重试任务', exact: true }).click()
    await expect.poll(() => retryCalls, { timeout: 5_000 }).toContain('task-failed')
    await expect(page.getByText('已重新发起任务')).toBeVisible({ timeout: 5_000 })

    await drawer
      .locator('.drawer-footer')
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

// ---- toast：× 要能用鼠标点，但不能盖住抽屉底部的按钮 ----

const TOAST_TASK = {
  ...TASKS[1],
  task_id: 'task-toast',
  batch_id: null,
  source_path: '/movies/Toast.mkv',
}

async function mockOneFailedTask(page: import('@playwright/test').Page) {
  await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
    const req = route.request()
    const reply = (data: unknown) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data }),
      })
    const match = req.url().match(/\/api\/netdisk-rapid\/tasks\/([^/?]+)(?:\/(retry|cancel))?$/)
    if (req.method() === 'GET' && !match) return reply({ items: [TOAST_TASK], next_cursor: null })
    if (req.method() === 'GET' && match && !match[2]) return reply(TOAST_TASK)
    if (req.method() === 'POST' && match?.[2] === 'retry')
      return reply({ task_id: TOAST_TASK.task_id })
    return route.fallback()
  })
}

async function settledToast(page: import('@playwright/test').Page, text: string) {
  const toast = page.locator('.toast', { hasText: text })
  // 等进场动画走完再量位置
  await waitForEnterTransition(toast)
  return toast
}

test.describe('操作提示（toast）', () => {
  test('× 用鼠标点得到，点了马上关掉', async ({ page }) => {
    await authAndMock(page)
    await mockOneFailedTask(page)
    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    const card = page.locator('.rapid-task-card', { hasText: 'Toast.mkv' })
    await expect(card).toBeVisible({ timeout: 10_000 })

    await card.getByRole('button', { name: '重试', exact: true }).click()
    const toast = await settledToast(page, '已重新发起任务')

    // 按坐标点真实鼠标：pointer-events:none 时点击会落到后面的页面上，toast 不会关
    const box = await toast.getByRole('button', { name: '关闭通知' }).boundingBox()
    expect(box).not.toBeNull()
    await page.mouse.click(box!.x + box!.width / 2, box!.y + box!.height / 2)
    // 自动消失要 3 秒：1 秒内不见了才是点掉的
    await expect(toast).toHaveCount(0, { timeout: 1_000 })
  })

  test('提示出现时抽屉底部的「关闭」照样点得到', async ({ page }) => {
    await authAndMock(page)
    await mockOneFailedTask(page)
    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await page
      .locator('.rapid-task-card', { hasText: 'Toast.mkv' })
      .getByRole('button', { name: '详情', exact: true })
      .click()
    const drawer = page.locator('.drawer')
    await expect(drawer).toBeVisible()

    await drawer.getByRole('button', { name: '重试任务', exact: true }).click()
    await settledToast(page, '已重新发起任务')

    expect(
      await buttonsCoveredByToastClose(page, '.drawer-footer'),
      '提示的 × 不能压在抽屉底部的按钮上',
    ).toEqual([])
    const close = drawer
      .locator('.drawer-footer')
      .getByRole('button', { name: '关闭', exact: true })
    await expect(close).toBeEnabled()
    await close.click({ timeout: 2_000 })
    await expect(drawer).not.toBeVisible()
  })
})
