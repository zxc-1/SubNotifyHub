import { expect, test } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_rapid 创建任务入口', () => {
  test('秒传页暴露新建转存任务入口并可提交 OpenList 路径', async ({ page }) => {
    await authAndMock(page)

    const createPayloads: Array<Record<string, unknown>> = []
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      const method = req.method()
      if (method === 'POST' && /\/api\/netdisk-rapid\/tasks$/.test(req.url())) {
        createPayloads.push(req.postDataJSON() as Record<string, unknown>)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: {
              task_id: 'task-new',
              kind: 'task',
              status: 'pending',
              accepted_at: '2026-01-01T00:00:00Z',
            },
          }),
        })
      }
      if (method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { items: [], next_cursor: null } }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })

    const openBtn = page.getByRole('button', { name: '新建转存任务' })
    await expect(openBtn).toBeVisible({ timeout: 10_000 })
    await openBtn.click()

    const dialog = page.getByRole('dialog', { name: '新建转存任务' })
    await expect(dialog).toBeVisible()
    await expect(dialog.getByLabel('OpenList 路径')).toBeVisible()
    await expect(dialog.getByLabel('115 目标目录 CID')).toBeVisible()

    await dialog.getByLabel('OpenList 路径').fill('/夸克网盘/电影/example.mkv')
    await dialog.getByLabel('115 目标目录 CID').fill('0')
    await dialog.getByRole('button', { name: '创建任务', exact: true }).click()

    await expect.poll(() => createPayloads.length, { timeout: 5_000 }).toBe(1)
    expect(createPayloads[0]).toMatchObject({
      source_type: 'openlist_path',
      path: '/夸克网盘/电影/example.mkv',
      target_type: '115_normal',
      target_cid: '0',
      allow_hybrid_hash: false,
      allow_upload_fallback: false,
    })
    await expect(page.getByText('任务已创建')).toBeVisible({ timeout: 5_000 })
  })

  test('115_open 目标可带 hybrid 与上传 fallback 选项提交', async ({ page }) => {
    await authAndMock(page)

    const createPayloads: Array<Record<string, unknown>> = []
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      if (req.method() === 'POST' && /\/api\/netdisk-rapid\/tasks$/.test(req.url())) {
        createPayloads.push(req.postDataJSON() as Record<string, unknown>)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: {
              task_id: 'task-open',
              kind: 'task',
              status: 'pending',
              accepted_at: '2026-01-01T00:00:00Z',
            },
          }),
        })
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { items: [], next_cursor: null } }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: '新建转存任务' }).click()

    const dialog = page.getByRole('dialog', { name: '新建转存任务' })
    await dialog.getByLabel('OpenList 路径').fill('/开放接口/电影/open.mkv')
    await dialog.getByLabel('115 目标目录 CID').fill('cid-open')
    await dialog.getByLabel('目标平台').selectOption('115_open')
    await dialog.getByLabel('允许混合哈希（小文件本地补算）').check()
    await dialog.getByLabel('混合哈希上限（字节，可选）').fill('1048576')
    await dialog.getByLabel('秒传未命中时允许上传兜底').check()
    await dialog.getByRole('button', { name: '创建任务', exact: true }).click()

    await expect.poll(() => createPayloads.length, { timeout: 5_000 }).toBe(1)
    expect(createPayloads[0]).toMatchObject({
      source_type: 'openlist_path',
      path: '/开放接口/电影/open.mkv',
      target_type: '115_open',
      target_cid: 'cid-open',
      allow_hybrid_hash: true,
      hybrid_max_bytes: 1048576,
      allow_upload_fallback: true,
    })
  })

  test('OpenList 目录创建返回 batch receipt 时展示批量创建提示', async ({ page }) => {
    await authAndMock(page)

    const createPayloads: Array<Record<string, unknown>> = []
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      const req = route.request()
      if (req.method() === 'POST' && /\/api\/netdisk-rapid\/tasks$/.test(req.url())) {
        createPayloads.push(req.postDataJSON() as Record<string, unknown>)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: {
              batch_id: 'batch-new',
              kind: 'batch',
              status: 'pending',
              expansion_status: 'pending',
              total_count: null,
              discovered_count: 0,
              accepted_at: '2026-01-01T00:00:00Z',
            },
          }),
        })
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { items: [], next_cursor: null } }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: '新建转存任务' }).click()

    const dialog = page.getByRole('dialog', { name: '新建转存任务' })
    await dialog.getByLabel('来源类型').selectOption('openlist_directory')
    await dialog.getByLabel('OpenList 路径').fill('/夸克网盘/剧集')
    await dialog.getByLabel('115 目标目录 CID').fill('0')
    await dialog.getByLabel('递归子目录').check()
    await dialog.getByRole('button', { name: '创建任务', exact: true }).click()

    await expect.poll(() => createPayloads.length, { timeout: 5_000 }).toBe(1)
    expect(createPayloads[0]).toMatchObject({
      source_type: 'openlist_directory',
      path: '/夸克网盘/剧集',
      recursive: true,
      target_type: '115_normal',
      target_cid: '0',
      allow_hybrid_hash: false,
      allow_upload_fallback: false,
    })
    await expect(page.getByText('批量任务已创建')).toBeVisible({ timeout: 5_000 })
  })
})
