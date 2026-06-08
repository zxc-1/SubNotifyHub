import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

const GROUP = {
  group_id: 'group-1',
  file_count: 2,
  total_size: 3000,
  reclaimable_size: 1000,
  match_type: 'exact',
  media_title: 'Duplicate Movie',
  recommended_file_id: 'file-keep',
}

const GROUP_DETAIL = {
  ...GROUP,
  files: [
    {
      file_id: 'file-keep',
      title: 'Duplicate Movie 4K',
      path: '/movies/keep.mkv',
      size: 2000,
      quality_score: 95,
      is_recommended: true,
      source: '115',
    },
    {
      file_id: 'file-drop',
      title: 'Duplicate Movie 1080p',
      path: '/movies/drop.mkv',
      size: 1000,
      quality_score: 70,
      source: '115',
    },
  ],
}

test.describe('admin_dedup 深度交互', () => {
  test('重复组抽屉可加白/推荐/清理，设置页列表可写入', async ({ page }) => {
    test.setTimeout(60_000)
    await authAndMock(page)

    const recommended: string[] = []
    const whitelisted: string[] = []
    const cleanPayloads: unknown[] = []
    const whitelistAdds: unknown[] = []
    const whitelistDeletes: string[] = []
    const pendingActions: string[] = []
    const operationUndos: string[] = []
    let activeTemplate: string | null = null
    const templateItems = [
      { name: 'safe', display_name: '安全模式', description: '仅提示', is_builtin: true },
      { name: 'custom', display_name: '自定义模板', description: '可删', is_builtin: false },
    ]
    const templateActivations: string[] = []
    const templateDeletes: string[] = []

    await page.route('**/admin/api/dedup/groups**', async (route) => {
      const req = route.request()
      if (req.method() === 'GET' && req.url().match(/\/groups\/group-1$/)) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: GROUP_DETAIL }),
        })
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { groups: [GROUP], total_count: 1, page: 1, page_size: 50 },
          }),
        })
      }
      return route.fallback()
    })
    await page.route('**/admin/api/dedup/files/**', async (route) => {
      const req = route.request()
      const url = req.url()
      const match = url.match(/\/files\/([^/]+)\/(recommend|whitelist|clean)$/)
      if (!match) return route.fallback()
      const [, fileId, action] = match
      if (action === 'recommend' && req.method() === 'GET') {
        recommended.push(fileId)
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { recommend: 'keep' } }),
        })
      }
      if (req.method() !== 'POST') return route.fallback()
      if (action === 'whitelist') whitelisted.push(fileId)
      if (action === 'clean') cleanPayloads.push({ file_id: fileId })
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.route('**/admin/api/dedup/clean/execute', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      cleanPayloads.push(JSON.parse(route.request().postData() ?? '{}'))
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true, op_id: 'op-new' } }),
      })
    })

    await page.route('**/admin/api/dedup/templates**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { templates: templateItems, active_template: activeTemplate },
        }),
      })
    })
    await page.route('**/admin/api/dedup/templates/active', async (route) => {
      if (route.request().method() !== 'PUT') return route.fallback()
      const body = JSON.parse(route.request().postData() ?? '{}') as { name?: string }
      const name = body.name ?? ''
      activeTemplate = name
      templateActivations.push(name)
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true, message: '已应用模板' } }),
      })
    })
    await page.route('**/admin/api/dedup/templates/*', async (route) => {
      if (route.request().method() !== 'DELETE') return route.fallback()
      const name = decodeURIComponent(
        route
          .request()
          .url()
          .match(/\/templates\/([^/?]+)/)?.[1] || '',
      )
      const index = templateItems.findIndex((item) => item.name === name)
      if (index >= 0) templateItems.splice(index, 1)
      if (activeTemplate === name) activeTemplate = null
      templateDeletes.push(name)
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.route('**/admin/api/dedup/whitelist**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: [
              {
                item_id: 'wl-1',
                kind: 'file',
                value: '/old.mkv',
                added_at: 1780700000,
                reason: '旧',
              },
            ],
            total_count: 1,
          },
        }),
      })
    })
    await page.route('**/admin/api/dedup/whitelist/file', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      whitelistAdds.push(JSON.parse(route.request().postData() ?? '{}'))
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { item_id: 'wl-new', kind: 'file', value: '/new.mkv' },
        }),
      })
    })
    await page.route('**/admin/api/dedup/whitelist/*', async (route) => {
      if (route.request().method() !== 'DELETE') return route.fallback()
      whitelistDeletes.push(
        decodeURIComponent(
          route
            .request()
            .url()
            .match(/\/whitelist\/([^/?]+)/)?.[1] || '',
        ),
      )
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.route('**/admin/api/dedup/operations**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            logs: [
              {
                op_id: 'op-1',
                kind: 'clean',
                target_count: 2,
                status: 'success',
                undoable: true,
                ts: 1780700000,
                total_size: 2048,
              },
            ],
            total_count: 1,
          },
        }),
      })
    })
    await page.route('**/admin/api/dedup/operations/*/undo', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      operationUndos.push(
        decodeURIComponent(
          route
            .request()
            .url()
            .match(/\/operations\/([^/]+)\/undo/)?.[1] || '',
        ),
      )
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.route('**/admin/api/dedup/pending**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: [
              {
                item_id: 'pd-1',
                title: 'New File',
                path: '/new.mkv',
                reason: 'exact',
                ts: 1780700000,
                new_file: { name: 'New File', path: '/new.mkv', size: 1000 },
                existing_files: [{ name: 'Old File', path: '/old.mkv', size: 1000 }],
                similarity_score: 0.98,
              },
            ],
            total_count: 1,
          },
        }),
      })
    })
    await page.route('**/admin/api/dedup/pending/*/approve', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      pendingActions.push(
        `approve:${decodeURIComponent(
          route
            .request()
            .url()
            .match(/\/pending\/([^/]+)\/approve/)?.[1] || '',
        )}`,
      )
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.route('**/admin/api/dedup/pending/batch/reject', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      pendingActions.push(`batch-reject:${route.request().postData()}`)
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })

    await page.goto('/admin/dedup', { waitUntil: 'domcontentloaded' })
    await expect(page.getByText('Duplicate Movie')).toBeVisible({ timeout: 10_000 })
    await page.locator('.dedup-group-card', { hasText: 'Duplicate Movie' }).click()
    const drawer = page.locator('#groupDrawer.open')
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('Duplicate Movie 4K')

    await drawer
      .locator('.dedup-file-row[data-file-id="file-drop"]')
      .getByRole('button', { name: '设为推荐' })
      .click()
    await expect.poll(() => recommended, { timeout: 5_000 }).toContain('file-drop')
    await drawer
      .locator('.dedup-file-row[data-file-id="file-drop"]')
      .getByRole('button', { name: '加白' })
      .click()
    await expect.poll(() => whitelisted, { timeout: 5_000 }).toContain('file-drop')
    await drawer.locator('.dedup-file-row[data-file-id="file-drop"] .file-check').click()
    await expect(drawer.getByRole('button', { name: '清理选中' })).toBeEnabled()
    await drawer.getByRole('button', { name: '清理选中' }).click()
    await expect(page.getByRole('heading', { name: /清理选中/ })).toBeVisible()
    await page
      .locator('.modal')
      .filter({ hasText: '清理选中' })
      .getByRole('button', { name: '清理', exact: true })
      .click()
    await expect
      .poll(() => cleanPayloads, { timeout: 5_000 })
      .toContainEqual({ file_ids: ['file-drop'] })
    await drawer.getByRole('button', { name: '关闭' }).click()
    await expect(page.locator('#groupDrawer.open')).toHaveCount(0)

    await page.getByRole('tab', { name: '设置' }).click()
    await expect(page).toHaveURL(/\/admin\/dedup\/settings$/)
    await expect(page.getByText('安全模式')).toBeVisible({ timeout: 10_000 })
    await page
      .locator('.template-card[data-name="safe"]')
      .getByRole('button', { name: '应用' })
      .click()
    await expect.poll(() => templateActivations, { timeout: 5_000 }).toContain('safe')
    await expect(page.locator('.template-card[data-name="safe"]')).toHaveClass(/is-active/)
    await expect(page.locator('.template-card[data-name="safe"]')).toContainText('当前')
    await expect(
      page.locator('.template-card[data-name="safe"]').getByRole('button', { name: '已生效' }),
    ).toBeDisabled()
    await page
      .locator('.template-card[data-name="custom"]')
      .getByRole('button', { name: '删除' })
      .click()
    await expect(page.getByRole('heading', { name: /删除模板/ })).toBeVisible()
    const deleteTemplateModal = page.locator('.modal').filter({ hasText: '删除模板' })
    await deleteTemplateModal.getByRole('button', { name: '删除', exact: true }).click()
    await expect.poll(() => templateDeletes, { timeout: 5_000 }).toContain('custom')
    await expect(page.locator('.template-card[data-name="custom"]')).toHaveCount(0)
    await expect(deleteTemplateModal).toBeHidden({ timeout: 5_000 })

    await page.getByRole('button', { name: '＋ 文件' }).click()
    await expect(page.locator('#wl-add-modal')).toBeVisible()
    await expect(page.getByRole('heading', { name: '添加文件到白名单' })).toBeVisible()
    await page.locator('#wl-add-path').fill('/new.mkv')
    await page.locator('#wl-add-reason').fill('保留版本')
    await page.locator('#wl-add-confirm').click()
    await expect
      .poll(() => whitelistAdds, { timeout: 5_000 })
      .toContainEqual({ value: '/new.mkv', reason: '保留版本' })
    await page.locator('tr', { hasText: '/old.mkv' }).getByRole('button', { name: '删除' }).click()
    await expect(page.getByRole('heading', { name: '从白名单移除？' })).toBeVisible()
    await page
      .locator('.modal')
      .filter({ hasText: '从白名单移除？' })
      .getByRole('button', { name: '移除' })
      .click()
    await expect.poll(() => whitelistDeletes, { timeout: 5_000 }).toContain('wl-1')

    await page.locator('tr[data-op-id="op-1"]').getByRole('button', { name: '撤销' }).click()
    await expect(page.getByRole('heading', { name: '撤销该操作？' })).toBeVisible()
    await page
      .locator('.modal')
      .filter({ hasText: '撤销该操作？' })
      .getByRole('button', { name: '撤销' })
      .click()
    await expect.poll(() => operationUndos, { timeout: 5_000 }).toContain('op-1')

    await page.locator('tr[data-item-id="pd-1"]').getByRole('button', { name: '确认' }).click()
    await expect.poll(() => pendingActions, { timeout: 5_000 }).toContain('approve:pd-1')
    await page.locator('tr[data-item-id="pd-1"] .pd-check').check({ force: true })
    await page.locator('[data-act="batch-reject"]').click()
    await expect(page.getByRole('heading', { name: /批量拒绝/ })).toBeVisible()
    await page
      .locator('.modal')
      .filter({ hasText: '批量拒绝' })
      .getByRole('button', { name: '拒绝' })
      .click()
    await expect
      .poll(() => pendingActions.some((x) => x.startsWith('batch-reject:')), { timeout: 5_000 })
      .toBe(true)
  })
})
