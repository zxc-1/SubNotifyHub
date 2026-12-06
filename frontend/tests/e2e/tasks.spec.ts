import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'
import { mockNativeMedia, sseFrame } from './media-helpers'
import { makeJob, makeRapidTask } from '../fixtures/media/jobs'

// 任务中心（原生媒体后端）：调度台各区、写请求的幂等键、结果未知时原样重发、事件推送换分区、设置只提交改过的字段。

const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString()

function boardJobs() {
  return [
    makeJob({
      job_id: 'job_run',
      task_name: '绝命毒师',
      state: 'running',
      revision: 3,
      progress: { phase: 'scan', processed: 5, total: 20, unit: 'files' },
      actions: { cancel: true, retry: false, resume: false, reprioritize: false },
    }),
    makeJob({
      job_id: 'job_fail',
      task_name: '黑镜',
      state: 'failed',
      finished_at: minutesAgo(30),
      error: { code: 'LEASE_LOST', message: '执行租约丢失' },
      actions: { cancel: false, retry: true, resume: false, reprioritize: false },
    }),
    makeJob({
      job_id: 'job_queue',
      task_name: '三体',
      state: 'queued',
      available_at: minutesAgo(1),
      actions: { cancel: true, retry: false, resume: false, reprioritize: true },
    }),
  ]
}

test.describe('任务中心', () => {
  test('原生后端没部署时说明原因，不报错', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/tasks', { waitUntil: 'domcontentloaded' })
    await expect(page.getByText('任务中心暂时不可用')).toBeVisible()
    await expect(page.getByText('当前后端版本没有原生媒体接口')).toBeVisible()
  })

  test('调度台按区显示：需要处理、进行中（含秒传）、排队', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page, { jobs: boardJobs(), rapid: [makeRapidTask()] })
    await page.goto('/admin/tasks', { waitUntil: 'domcontentloaded' })

    const attention = page.locator('[data-section="attention"]')
    await expect(attention.locator('[data-job="job_fail"]')).toContainText(
      '执行租约丢失（LEASE_LOST）',
    )
    const running = page.locator('[data-section="running"]')
    await expect(running.locator('[data-job="job_run"]')).toContainText('5 / 20 个文件')
    await expect(running.locator('[data-engine="rapid"]')).toContainText('上传中')
    await expect(page.locator('[data-section="queue"] [data-queue-row]')).toContainText('三体')
    await expect(page.locator('[aria-label="调度"]')).toContainText('执行中')
    // 上限取 /health 的 worker.capacity（夹具是 1），不是任务设置里的同时执行数（夹具是 2）
    await expect(page.locator('[data-fact="running"] dd')).toHaveText('1 / 1')
  })

  test('取消请求带幂等键和 expected_revision', async ({ page }) => {
    await authAndMock(page)
    const mock = await mockNativeMedia(page, { jobs: boardJobs() })
    await page.goto('/admin/tasks', { waitUntil: 'domcontentloaded' })

    await page.locator('[data-job="job_run"] [data-action="cancel"]').click()
    // 取消前先确认，确认框写明已保存的文件不会删
    const ask = page.locator('.modal')
    await expect(ask).toContainText('已经保存到网盘的文件不会删掉')
    expect(mock.writes).toHaveLength(0)
    await ask.getByRole('button', { name: '取消任务' }).click()
    await expect.poll(() => mock.writes.length).toBe(1)
    const [write] = mock.writes
    expect(write.path).toBe('/jobs/job_run/cancel')
    expect(write.body).toEqual({ expected_revision: 3 })
    expect(write.key).toMatch(/^[0-9a-f-]{36}$/)
  })

  test('写请求中断后显示「结果未确认」，用同一个请求再试时幂等键不变', async ({ page }) => {
    await authAndMock(page)
    const mock = await mockNativeMedia(page, { jobs: boardJobs() })
    let aborted = false
    mock.onWrite = () => {
      if (aborted) return undefined
      aborted = true
      return 'abort'
    }
    await page.goto('/admin/tasks', { waitUntil: 'domcontentloaded' })

    await page.locator('[data-job="job_run"] .tc-job-main').click()
    const drawer = page.locator('.drawer')
    await drawer.locator('[data-job-action="cancel"]').click()
    await page.locator('.modal').getByRole('button', { name: '取消任务' }).click()
    await expect(drawer.getByText('已经发出，但没收到结果')).toBeVisible()
    await drawer.getByRole('button', { name: '用同一个请求再试' }).click()
    await expect.poll(() => mock.writes.length).toBe(2)
    expect(mock.writes[1].key).toBe(mock.writes[0].key)
    expect(mock.writes[1].body).toEqual(mock.writes[0].body)
  })

  test('事件流推来状态变化后，任务换到对应分区', async ({ page }) => {
    await authAndMock(page)
    const mock = await mockNativeMedia(page, { jobs: boardJobs() })
    await page.goto('/admin/tasks', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-section="running"] [data-job="job_run"]')).toBeVisible()

    // 调度台读完以后后端才变：下一次事件流连接（假后端每次发完就断，客户端 1 秒后接上）推来 job.updated，
    // 前端按 revision 合并后补读详情
    mock.jobs.set(
      'job_run',
      makeJob({
        ...mock.jobs.get('job_run')!,
        state: 'waiting_review',
        revision: 4,
        actions: { cancel: true, retry: false, resume: true, reprioritize: false },
      }),
    )
    mock.events.push(
      sseFrame(101, 'job.updated', {
        job_id: 'job_run',
        payload: { revision: 4, state: 'waiting_review' },
      }),
    )

    const attention = page.locator('[data-section="attention"]')
    await expect(attention.locator('[data-job="job_run"]')).toBeVisible()
    await expect(attention.locator('[data-job="job_run"] [data-action="resume"]')).toBeVisible()
    await expect(page.locator('[data-section="running"] [data-job="job_run"]')).toHaveCount(0)
  })

  test('刷新前没收到结果的操作：刷新后页头提示，原样重发用同一个幂等键', async ({ page }) => {
    await authAndMock(page)
    const mock = await mockNativeMedia(page, { jobs: boardJobs() })
    // 模拟上次页面留下的记录：在应用脚本跑之前写进 sessionStorage
    await page.addInitScript(() => {
      sessionStorage.setItem(
        'snh.media.pendingWrites.v1',
        JSON.stringify([
          {
            key: '7f1e0d2c-3b4a-4c5d-8e6f-a1b2c3d4e5f6',
            method: 'POST',
            path: '/api/media/jobs/job_fail/retry',
            body: { expected_revision: 1 },
            description: '重试任务：黑镜',
            sensitive: false,
            createdAt: Date.now() - 120_000,
          },
        ]),
      )
    })
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    const bar = page.locator('[data-test="pending-writes"]')
    await expect(bar).toContainText('有 1 个操作结果未确认')
    await bar.locator('[data-action="resend"]').click()
    await expect.poll(() => mock.writes.length).toBe(1)
    expect(mock.writes[0]).toMatchObject({
      path: '/jobs/job_fail/retry',
      key: '7f1e0d2c-3b4a-4c5d-8e6f-a1b2c3d4e5f6',
      body: { expected_revision: 1 },
    })
    await expect(bar).toHaveCount(0)
  })

  test('设置只提交改过的字段，带当前 revision', async ({ page }) => {
    await authAndMock(page)
    const mock = await mockNativeMedia(page)
    await page.goto('/admin/tasks/settings', { waitUntil: 'domcontentloaded' })

    await page.locator('input[data-field="worker_concurrency"]').fill('3')
    await page.locator('[data-test="settings-save"]').click()
    await expect.poll(() => mock.writes.length).toBe(1)
    expect(mock.writes[0]).toMatchObject({
      method: 'PATCH',
      path: '/config',
      body: { expected_revision: 7, patch: { worker_concurrency: 3 } },
    })
    expect(mock.writes[0].key).toBeTruthy()
    await expect(page.getByText('没有改动')).toBeVisible()
  })
})
