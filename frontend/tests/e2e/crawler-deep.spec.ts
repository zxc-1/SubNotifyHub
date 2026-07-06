import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

const META = {
  sources: [
    {
      id: 'sht',
      label: 'SHT',
      supports_page_limit: true,
      default_page_limit: 2,
      max_page_limit: 5,
    },
    { id: 't66y', label: 'T66Y', supports_page_limit: false },
  ],
  sections_by_source: { sht: ['电影', '剧集'], t66y: ['综合'] },
  defaults: { source: 'sht' },
}

const TASK = {
  id: 'task-1',
  name: '每日电影',
  enabled: true,
  sources: ['sht'],
  sections: ['电影'],
  sections_by_source: { sht: ['电影'] },
  keywords: ['Alpha'],
  freq: 'daily',
  page_limit: 2,
  lastRun: 0,
  lastOk: true,
  lastCount: 2,
  healthStatus: 'ready',
  runStatus: 'ready',
  spark: [1, 2, 3],
}

test.describe('admin_crawler 深度交互', () => {
  test('任务页可新建、搜索、批量运行、编辑删除和保存设置', async ({ page }) => {
    await authAndMock(page)

    let tasks = [TASK]
    let upsertPayload: unknown = null
    const runIds: string[] = []
    const removeIds: string[] = []
    let settingsPayload: unknown = null

    await page.route('**/crawler/api/meta**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: META }),
      })
    })
    await page.route('**/crawler/api/tasks**', async (route) => {
      const req = route.request()
      const url = new URL(req.url())
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: tasks }),
        })
      }
      if (req.method() === 'POST' && url.pathname.endsWith('/tasks/upsert')) {
        upsertPayload = JSON.parse(req.postData() ?? '{}')
        const body = upsertPayload as typeof TASK
        const saved = {
          ...TASK,
          ...body,
          id: body.id || 'task-new',
          enabled: body.enabled ?? true,
          healthStatus: 'ready',
          runStatus: 'ready',
          spark: [1, 1, 2],
        }
        tasks = tasks.filter((t) => t.id !== saved.id).concat(saved)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: saved }),
        })
      }
      if (req.method() === 'POST' && url.pathname.endsWith('/tasks/run')) {
        const id = url.searchParams.get('id') || ''
        runIds.push(id)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { got: 3, task: { ...TASK, id, runStatus: 'ready' } },
          }),
        })
      }
      if (req.method() === 'POST' && url.pathname.endsWith('/tasks/remove')) {
        const id = url.searchParams.get('id') || ''
        removeIds.push(id)
        tasks = tasks.filter((t) => t.id !== id)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { ok: true } }),
        })
      }
      if (req.method() === 'POST' && url.pathname.endsWith('/tasks/toggle')) {
        const id = url.searchParams.get('id') || ''
        const enabled = url.searchParams.get('enabled') === 'true'
        tasks = tasks.map((t) => (t.id === id ? { ...t, enabled } : t))
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { ok: true } }),
        })
      }
      return route.fallback()
    })
    await page.route('**/crawler/api/settings**', async (route) => {
      const req = route.request()
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: {
              defaults: {
                target: '115',
                save_path: '/old',
                save_path_115: '/old',
                save_path_cd2: '/cd2-old',
              },
              notify_enabled: true,
              browser_type: 'chromium',
            },
          }),
        })
      }
      if (req.method() === 'POST') {
        settingsPayload = JSON.parse(req.postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: {
              defaults: {
                target: 'cd2',
                save_path: '/cd2-new',
                save_path_115: '/old',
                save_path_cd2: '/cd2-new',
              },
              notify_enabled: false,
              browser_type: 'firefox',
            },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/crawler/tasks', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 2, name: '任务' })).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('.tasks-row')).toHaveCount(1)

    await page.locator('#tasksSearch').fill('每日')
    await expect(page.locator('.tasks-row')).toHaveCount(1)

    await page.locator('#tasksSelectAll').check()
    await expect(page.locator('#bulkBar')).toBeVisible()
    await page.locator('#bulkBar [data-bulk="run"]').click()
    await expect.poll(() => runIds, { timeout: 5_000 }).toContain('task-1')
    await expect(page.getByText('批量运行完成')).toBeVisible({ timeout: 5_000 })

    await page.locator('#btnNewTask').click()
    await expect(page.getByRole('heading', { name: '新建任务' })).toBeVisible()
    await page.locator('#taskName').fill('新建采集')
    await page.locator('#taskSections .chip-check', { hasText: '电影' }).click()
    await page.locator('#kwInput').fill('Gamma')
    await page.locator('#kwInput').press('Enter')
    await page.locator('#taskPageLimit').fill('3')
    await page.locator('.radio-option', { hasText: '仅手动' }).click()
    await page.locator('#btnSaveTask').click()
    await expect
      .poll(() => upsertPayload, { timeout: 5_000 })
      .toMatchObject({
        name: '新建采集',
        sources: ['sht'],
        keywords: ['Gamma'],
        page_limit: 3,
        freq: 'manual',
      })
    await expect(page.getByText('已创建任务')).toBeVisible({ timeout: 5_000 })

    await page.locator('.tasks-row', { hasText: '每日电影' }).locator('[data-act="edit"]').click()
    await expect(page.getByRole('heading', { name: '编辑任务' })).toBeVisible()
    await page.locator('#btnDeleteTask').click()
    await expect(page.getByRole('heading', { name: '确认删除这个任务？' })).toBeVisible()
    await page
      .getByRole('dialog')
      .filter({ hasText: '确认删除这个任务？' })
      .getByRole('button', { name: '删除', exact: true })
      .click()
    await expect.poll(() => removeIds, { timeout: 5_000 }).toContain('task-1')
    await expect(page.getByText('已删除任务')).toBeVisible({ timeout: 5_000 })

    await page.getByRole('button', { name: '设置' }).click()
    await expect(page.getByRole('heading', { name: '设置' })).toBeVisible()
    // cd2 的连接配置与保存路径已迁移到配置页：选中 cd2 时保存路径只读并给出提示。
    await page.locator('#settingsModal .radio-option', { hasText: 'CloudDrive2' }).click()
    await expect(page.locator('#settingsSavePath')).toHaveAttribute('readonly', '')
    await expect(
      page.locator('#settingsModal .form-hint').filter({ hasText: '配置页' }),
    ).toContainText('配置页')
    // 切回 115，弹窗只管 115 保存路径 / 浏览器 / 通知偏好。
    await page.locator('#settingsModal .radio-option', { hasText: '115 网盘' }).click()
    await page.locator('#settingsSavePath').fill('/new-115')
    await page.locator('#settingsModal .radio-option', { hasText: 'Firefox' }).click()
    await page.locator('#settingsModal .radio-option', { hasText: '开启投递结果通知' }).click()
    await page.locator('#settingsModal').getByRole('button', { name: '保存', exact: true }).click()
    await expect
      .poll(() => settingsPayload, { timeout: 5_000 })
      .toMatchObject({
        target: '115',
        save_path: '/new-115',
        save_path_115: '/new-115',
        browser_type: 'firefox',
        notify_enabled: false,
      })
    await expect(page.getByText('设置已保存')).toBeVisible({ timeout: 5_000 })
  })
})
