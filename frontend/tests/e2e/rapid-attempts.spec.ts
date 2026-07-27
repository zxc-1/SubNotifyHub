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
  pending_reason: null,
  pending_name: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:02:00Z',
}

const CLUTTERED_TASK = {
  ...TASK,
  error_code: 'OPENLIST_API_FAILED',
  error_message: 'object not found',
}

const RUNNING_TASK = {
  ...TASK,
  task_id: 'task-running',
  source_identity: 'source:task-running',
  source_path: '/movies/Running.mkv',
  status: 'rapiding',
  error_code: null,
  error_message: null,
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

const CLUTTERED_ATTEMPTS = [
  {
    transfer_mode: 'reject',
    phase: 'submit',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-01-01T00:00:00Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'resume',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 2,
    created_at: '2026-01-01T00:00:10Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'resume',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 3,
    created_at: '2026-01-01T00:00:20Z',
  },
  {
    transfer_mode: 'metadata_bridge',
    phase: 'source_metadata_bridge',
    material_mode: 'reject',
    source_stage: 'openlist',
    reason: 'source_metadata_bridge',
    error_code: null,
    error_message: null,
    run_no: 2,
    created_at: '2026-01-01T00:00:30Z',
  },
  {
    transfer_mode: 'metadata_bridge',
    phase: 'preflight_range',
    material_mode: 'reject',
    source_stage: 'openlist',
    reason: 'preflight_range',
    error_code: null,
    error_message: null,
    run_no: 2,
    created_at: '2026-01-01T00:00:40Z',
  },
  {
    transfer_mode: 'target_hash_rapid',
    phase: 'target_rapid_init',
    material_mode: 'hybrid_hash_then_rapid',
    source_stage: 'hybrid',
    reason: 'streamed_hash',
    error_code: 'TARGET_RAPID_MISS',
    error_message: 'target rapid miss',
    run_no: 2,
    created_at: '2026-01-01T00:01:00Z',
  },
  {
    transfer_mode: 'direct_link_only',
    phase: 'direct_link_only',
    material_mode: 'hybrid_hash_then_rapid',
    source_stage: 'hybrid',
    reason: 'direct_link_only',
    error_code: 'DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED',
    error_message: 'direct link is available but no target file was created',
    run_no: 2,
    created_at: '2026-01-01T00:01:10Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'await_confirmation',
    material_mode: 'hybrid_hash_then_rapid',
    source_stage: 'hybrid',
    reason: 'await_confirmation.upload_fallback',
    error_code: null,
    error_message: null,
    run_no: 2,
    created_at: '2026-01-01T00:01:20Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'confirm',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 4,
    created_at: '2026-01-01T00:01:30Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'target_rapid_init',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: 'OPENLIST_API_FAILED',
    error_message: 'object not found',
    run_no: 4,
    created_at: '2026-01-01T00:02:00Z',
  },
]

const RETRY_ATTEMPTS = [
  ...ATTEMPTS,
  {
    transfer_mode: 'target_hash_rapid',
    phase: 'target_sign_check',
    material_mode: 'strict_rapid',
    source_stage: 'openlist',
    reason: 'target_sign_check',
    error_code: null,
    error_message: null,
    run_no: 2,
    created_at: '2026-01-01T00:02:30Z',
  },
]

const CANCEL_ATTEMPTS = [
  {
    transfer_mode: 'reject',
    phase: 'cancel',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-01-01T00:02:20Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'cleanup',
    material_mode: 'strict_rapid',
    source_stage: 'openlist',
    reason: 'cancel_requested',
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-01-01T00:02:30Z',
  },
]

const AWAITING_TASK = {
  ...TASK,
  task_id: 'task-awaiting',
  source_identity: 'source:task-awaiting',
  source_path: '/movies/Movie.mkv',
  status: 'awaiting_confirmation',
  transfer_mode: 'target_hash_rapid',
  material_mode: 'hybrid_hash_then_rapid',
  source_stage: 'hybrid',
  progress_bytes: 0,
  total_bytes: 2_111_126_885,
  error_code: null,
  error_message: null,
  pending_reason: 'upload_fallback',
  pending_name: 'Movie.mkv',
}

const MOVE_AWAITING_TASK = {
  ...TASK,
  task_id: 'task-move',
  source_type: 'openlist_path',
  provider: 'quark_share',
  source_identity: 'owned:task-move',
  source_path: '/夸克网盘/SubNotifyHub-Rapid-task-move/Movie.mkv',
  target_cid: '987654',
  status: 'awaiting_confirmation',
  transfer_mode: 'openlist_move',
  progress_bytes: 0,
  total_bytes: 2_111_126_885,
  error_code: null,
  error_message: null,
  pending_reason: 'openlist_move',
  pending_name: 'Movie.mkv',
}

const MOVE_RUNNING_TASK = {
  ...MOVE_AWAITING_TASK,
  status: 'moving',
  progress_bytes: 50_331_648,
  pending_reason: null,
  pending_name: null,
  updated_at: '2026-01-01T00:02:01Z',
}

const AWAITING_ATTEMPTS = [
  {
    transfer_mode: 'metadata_bridge',
    phase: 'source_metadata_bridge',
    material_mode: 'reject',
    source_stage: 'openlist',
    reason: 'source_metadata_bridge',
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-01-01T00:00:30Z',
  },
  {
    transfer_mode: 'direct_link_only',
    phase: 'direct_link_only',
    material_mode: 'hybrid_hash_then_rapid',
    source_stage: 'hybrid',
    reason: 'direct_link_only',
    error_code: 'DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED',
    error_message: 'direct link is available but no target file was created',
    run_no: 1,
    created_at: '2026-01-01T00:01:30Z',
  },
  {
    transfer_mode: 'reject',
    phase: 'await_confirmation',
    material_mode: 'hybrid_hash_then_rapid',
    source_stage: 'hybrid',
    reason: 'await_confirmation.upload_fallback',
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-01-01T00:02:00Z',
  },
]

test.describe('admin_rapid 任务尝试轨迹', () => {
  test('详情只展示最多四条关键进展且不存在技术详情', async ({ page }) => {
    await authAndMock(page)

    await page.route('**/api/netdisk-rapid/tasks/task-failed/attempts', async (route) => {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items: CLUTTERED_ATTEMPTS } }),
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
          body: JSON.stringify({ success: true, data: CLUTTERED_TASK }),
        })
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { items: [CLUTTERED_TASK], next_cursor: null },
          }),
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
    const drawer = page.locator('.drawer')
    await expect(drawer).toBeVisible()

    await expect(drawer.getByText('关键进展')).toBeVisible({ timeout: 5_000 })
    await expect(drawer.locator('.rapid-key-progress-item')).toHaveCount(4)
    await expect(drawer).toContainText('源文件已就绪')
    await expect(drawer).toContainText('115 秒传未命中')
    await expect(drawer).toContainText('已确认继续入库')
    await expect(drawer).toContainText('PowerList 中已找不到源文件')
    await expect(drawer.getByText('技术详情', { exact: true })).toHaveCount(0)
    await expect(drawer.getByText('target_rapid_init', { exact: true })).toHaveCount(0)
    await expect(drawer.getByText('hybrid_hash_then_rapid', { exact: true })).toHaveCount(0)
    await expect(drawer.getByText('第 2 次', { exact: true })).toHaveCount(0)
  })

  test('重试当前抽屉任务后刷新尝试轨迹', async ({ page }) => {
    await authAndMock(page)

    let attemptsCalls = 0
    await page.route('**/api/netdisk-rapid/tasks/task-failed/attempts', async (route) => {
      attemptsCalls += 1
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { items: attemptsCalls === 1 ? ATTEMPTS : RETRY_ATTEMPTS },
        }),
      })
    })

    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      if (req.url().includes('/attempts')) return route.fallback()
      const matchTask = req.url().match(/\/api\/netdisk-rapid\/tasks\/([^/?]+)(?:\/(retry))?$/)
      if (matchTask) {
        const [, taskId, action] = matchTask
        if (req.method() === 'POST' && action === 'retry') {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
              success: true,
              data: {
                task_id: taskId,
                kind: 'task',
                status: 'pending',
                accepted_at: '2026-01-01T00:02:10Z',
              },
            }),
          })
        }
        if (req.method() === 'GET' && !action) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ success: true, data: { ...TASK, status: 'pending' } }),
          })
        }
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
    await page
      .locator('.rapid-task-card', { hasText: 'Failed.mkv' })
      .getByRole('button', { name: '详情', exact: true })
      .click()
    const drawer = page.locator('.drawer')
    await expect(drawer).toContainText('115 秒传未命中')

    await drawer.getByRole('button', { name: '重试任务', exact: true }).click()

    await expect.poll(() => attemptsCalls, { timeout: 5_000 }).toBeGreaterThanOrEqual(2)
    await expect(drawer).toContainText('已尝试 115 秒传')
  })

  test('取消当前抽屉任务后刷新尝试轨迹', async ({ page }) => {
    await authAndMock(page)

    let attemptsCalls = 0
    await page.route('**/api/netdisk-rapid/tasks/task-running/attempts', async (route) => {
      attemptsCalls += 1
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { items: attemptsCalls === 1 ? ATTEMPTS : CANCEL_ATTEMPTS },
        }),
      })
    })

    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      if (req.url().includes('/attempts')) return route.fallback()
      const matchTask = req.url().match(/\/api\/netdisk-rapid\/tasks\/([^/?]+)(?:\/(cancel))?$/)
      if (matchTask) {
        const [, , action] = matchTask
        if (req.method() === 'POST' && action === 'cancel') {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ success: true, data: { ...RUNNING_TASK, status: 'cancelled' } }),
          })
        }
        if (req.method() === 'GET' && !action) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ success: true, data: RUNNING_TASK }),
          })
        }
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { items: [RUNNING_TASK], next_cursor: null },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await page
      .locator('.rapid-task-card', { hasText: 'Running.mkv' })
      .getByRole('button', { name: '详情', exact: true })
      .click()
    const drawer = page.locator('.drawer')
    await expect(drawer).toContainText('115 秒传未命中')

    await drawer.getByRole('button', { name: '取消任务', exact: true }).click()
    await page
      .getByRole('dialog', { name: '取消该任务？' })
      .getByRole('button', { name: '取消任务', exact: true })
      .click()

    await expect.poll(() => attemptsCalls, { timeout: 5_000 }).toBeGreaterThanOrEqual(2)
    await expect(drawer).toContainText('任务已取消')
    await expect(drawer.getByText('cleanup', { exact: true })).toHaveCount(0)
  })

  test('等待确认任务显示中文结果并可继续入库', async ({ page }) => {
    await authAndMock(page)

    let confirmed = false
    let confirmCalls = 0
    await page.route('**/api/netdisk-rapid/tasks/task-awaiting/attempts', async (route) => {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items: AWAITING_ATTEMPTS } }),
      })
    })

    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      if (req.url().includes('/attempts')) return route.fallback()
      const matchTask = req
        .url()
        .match(/\/api\/netdisk-rapid\/tasks\/(task-awaiting)(?:\/(confirm))?$/)
      if (matchTask) {
        const [, taskId, action] = matchTask
        if (req.method() === 'POST' && action === 'confirm') {
          confirmed = true
          confirmCalls += 1
          return route.fulfill({
            status: 202,
            contentType: 'application/json',
            body: JSON.stringify({
              success: true,
              data: {
                task_id: taskId,
                kind: 'task',
                status: 'pending',
                accepted_at: '2026-01-01T00:02:10Z',
              },
            }),
          })
        }
        if (req.method() === 'GET' && !action) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
              success: true,
              data: confirmed
                ? { ...AWAITING_TASK, status: 'pending', pending_reason: null, pending_name: null }
                : AWAITING_TASK,
            }),
          })
        }
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { items: [AWAITING_TASK], next_cursor: null },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    const card = page.locator('.rapid-task-card', { hasText: 'Movie.mkv' })
    await expect(card).toContainText('等待确认')
    await card.getByRole('button', { name: '详情', exact: true }).click()

    const drawer = page.locator('.drawer')
    await expect(drawer).toContainText('历史任务等待继续入库')
    await expect(drawer).toContainText('继续入库，或取消任务')
    await expect(drawer).toContainText('源文件已就绪')
    await expect(drawer).toContainText('等待继续入库')
    await expect(drawer.getByText('hybrid_hash_then_rapid', { exact: true })).toHaveCount(0)
    await expect(drawer.getByText('技术详情', { exact: true })).toHaveCount(0)

    await drawer.getByRole('button', { name: '继续入库', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '继续入库？' })
    await expect(dialog).toContainText('未命中则通过 PowerList 传输')
    await dialog.getByRole('button', { name: '继续入库', exact: true }).click()

    await expect.poll(() => confirmCalls).toBe(1)
    await expect(page.getByText('已确认，任务将继续入库')).toBeVisible()
    await expect(drawer.getByRole('button', { name: '继续入库', exact: true })).toHaveCount(0)
  })

  test('移动确认简洁且列表与详情实时同步进度', async ({ page }) => {
    await authAndMock(page)

    let confirmed = false
    let confirmCalls = 0
    let taskGets = 0
    await page.route('**/api/netdisk-rapid/tasks/task-move/attempts', async (route) => {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: [
              {
                transfer_mode: 'openlist_move',
                phase: 'source_metadata_bridge',
                material_mode: 'reject',
                source_stage: 'openlist',
                reason: 'internal move preparation',
                error_code: null,
                error_message: null,
                run_no: 1,
                created_at: '2026-01-01T00:01:00Z',
              },
            ],
          },
        }),
      })
    })
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const request = route.request()
      if (request.url().includes('/attempts')) return route.fallback()
      const matchTask = request
        .url()
        .match(/\/api\/netdisk-rapid\/tasks\/(task-move)(?:\/(confirm))?$/)
      if (matchTask) {
        const [, taskId, action] = matchTask
        if (request.method() === 'POST' && action === 'confirm') {
          confirmed = true
          confirmCalls += 1
          return route.fulfill({
            status: 202,
            contentType: 'application/json',
            body: JSON.stringify({
              success: true,
              data: {
                task_id: taskId,
                kind: 'task',
                status: 'pending',
                accepted_at: '2026-01-01T00:02:00Z',
              },
            }),
          })
        }
        if (request.method() === 'GET' && !action) {
          if (!confirmed) {
            return route.fulfill({
              status: 200,
              contentType: 'application/json',
              body: JSON.stringify({ success: true, data: MOVE_AWAITING_TASK }),
            })
          }
          taskGets += 1
          const task =
            taskGets === 1
              ? MOVE_RUNNING_TASK
              : {
                  ...MOVE_RUNNING_TASK,
                  progress_bytes: 1_073_741_824,
                  updated_at: '2026-01-01T00:02:03Z',
                }
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ success: true, data: task }),
          })
        }
      }
      if (request.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { items: [MOVE_AWAITING_TASK], next_cursor: null },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    const card = page.locator('.rapid-task-card', { hasText: 'Movie.mkv' })
    await expect(card).toContainText('等待确认')
    await card.getByRole('button', { name: '详情', exact: true }).click()

    const drawer = page.locator('.drawer')
    await expect(drawer).toContainText('历史任务等待继续入库')
    await expect(drawer.getByRole('button', { name: '继续入库', exact: true })).toBeVisible()
    // 「PowerList 传输」如今是用户可见的产品叙述（结论区/传输方式都会提到），
    // 不再列入禁词；内部标识（provider/cid/内部路径）仍不得暴露。
    for (const technicalText of [
      '来源类型',
      '来源平台',
      '来源路径',
      '目标类型',
      '目标目录',
      '关键进展',
      'quark_share',
      '987654',
      '/夸克网盘',
    ]) {
      await expect(drawer.getByText(technicalText, { exact: false })).toHaveCount(0)
    }

    await drawer.getByRole('button', { name: '继续入库', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '继续入库？' })
    await expect(dialog).toContainText('未命中则通过 PowerList 传输')
    await expect(dialog).not.toContainText('task-move')
    await expect(dialog).not.toContainText('/夸克网盘')
    await dialog.getByRole('button', { name: '继续入库', exact: true }).click()

    await expect.poll(() => confirmCalls).toBe(1)
    await expect(page.getByText('已确认，任务将继续入库')).toBeVisible()
    await expect(card).toContainText('PowerList 传输中')
    await expect(card).toContainText('48.0 MB')
    await expect(drawer).toContainText('PowerList 传输中')
    await expect(drawer.locator('.rapid-result-progress')).toContainText('48.0 MB')

    await expect.poll(() => taskGets, { timeout: 5_000 }).toBeGreaterThanOrEqual(2)
    await expect(card).toContainText('1.00 GB')
    await expect(drawer.locator('.rapid-result-progress')).toContainText('1.00 GB')
    expect(confirmCalls).toBe(1)
  })

  test('WS 静默时卡片和详情仍在两秒内同步最新进度', async ({ page }) => {
    await authAndMock(page)

    const initial = {
      ...RUNNING_TASK,
      task_id: 'task-hashing',
      source_identity: 'source:task-hashing',
      source_path: '/movies/83 4K.mkv',
      status: 'hashing',
      transfer_mode: 'reject',
      progress_bytes: 50_331_648,
      total_bytes: 2_111_126_885,
    }
    const updated = {
      ...initial,
      progress_bytes: 1_073_741_824,
      updated_at: '2026-01-01T00:02:02Z',
    }
    let taskGets = 0
    let attemptsCalls = 0

    await page.route('**/api/netdisk-rapid/tasks/task-hashing/attempts', async (route) => {
      attemptsCalls += 1
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items: [] } }),
      })
    })
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const request = route.request()
      if (request.url().includes('/attempts')) return route.fallback()
      if (request.method() === 'GET' && /\/tasks\/task-hashing(?:\?.*)?$/.test(request.url())) {
        taskGets += 1
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: updated }),
        })
      }
      if (request.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { items: [initial], next_cursor: null },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    const card = page.locator('.rapid-task-card', { hasText: '83 4K.mkv' })
    await expect(card).toContainText('48.0 MB')
    await expect(card).not.toContainText('未完成传输')
    await card.getByRole('button', { name: '详情', exact: true }).click()

    const drawer = page.locator('.drawer')
    await expect(drawer.locator('.rapid-result-progress')).toContainText('48.0 MB')
    await expect.poll(() => taskGets, { timeout: 5000 }).toBeGreaterThanOrEqual(1)
    await expect(card).toContainText('1.00 GB')
    await expect(drawer.locator('.rapid-result-progress')).toContainText('1.00 GB')
    expect(attemptsCalls).toBe(1)
  })
})
