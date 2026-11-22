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
  test('重复组抽屉可改保留版本 / 预览后清理，规则弹窗可应用/删除模板', async ({ page }) => {
    test.setTimeout(60_000)
    await authAndMock(page)

    const recommended: Array<{ fileId: string; method: string; taskId: string | null }> = []
    const cleanPayloads: unknown[] = []
    let activeTemplate: string | null = null
    const templateItems = [
      { name: 'safe', display_name: '安全模式', description: '仅提示', is_builtin: true },
      { name: 'custom', display_name: '自定义模板', description: '可删', is_builtin: false },
    ]
    const templateActivations: string[] = []
    const templateDeletes: string[] = []

    await page.route('**/admin/api/dedup/groups**', async (route) => {
      const req = route.request()
      const url = new URL(req.url())
      if (req.method() === 'GET' && url.pathname.endsWith('/groups/group-1')) {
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
            data: {
              groups: [GROUP],
              total_count: 1,
              page: 1,
              page_size: 50,
              task_id: 'scan-1',
            },
          }),
        })
      }
      return route.fallback()
    })
    await page.route('**/admin/api/dedup/files/**', async (route) => {
      const req = route.request()
      const url = new URL(req.url())
      const match = url.pathname.match(/\/files\/([^/]+)\/(recommend|clean)$/)
      if (!match) return route.fallback()
      const [, fileId, action] = match
      if (action === 'recommend' && req.method() === 'POST') {
        recommended.push({ fileId, method: req.method(), taskId: url.searchParams.get('task_id') })
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { file_id: fileId, group_id: 'group-1', old_recommended_id: 'file-keep' },
          }),
        })
      }
      if (req.method() !== 'POST') return route.fallback()
      if (action === 'clean') cleanPayloads.push({ file_id: fileId })
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.route('**/admin/api/dedup/clean/preview', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      const payload = JSON.parse(route.request().postData() ?? '{}')
      cleanPayloads.push(payload)
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            plan_id: 'plan-e2e',
            items: payload.file_ids.map((fileId: string) => ({
              file_id: fileId,
              allowed: true,
              status: 'planned',
              remote_action: 'trash',
              local_action: 'none',
              warnings: [],
              size_bytes: 1000,
            })),
            summary: { executable_items: payload.file_ids.length, blocked_items: 0 },
          },
        }),
      })
    })
    await page.route('**/admin/api/dedup/clean/execute', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      const payload = JSON.parse(route.request().postData() ?? '{}')
      cleanPayloads.push(payload)
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            plan_id: payload.plan_id,
            status: 'completed',
            success_count: 1,
            failed_count: 0,
          },
        }),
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

    await page.goto('/admin/dedup', { waitUntil: 'domcontentloaded' })
    await expect(page.getByText('Duplicate Movie')).toBeVisible({ timeout: 10_000 })
    await page.locator('.dedup-group-card', { hasText: 'Duplicate Movie' }).click()
    const drawer = page.locator('.drawer')
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('Duplicate Movie 4K')

    // 版本对比表：每列一个版本，列头「保留」单选（原「设为推荐」）
    const dropColumn = drawer.locator('.vc-head[data-file-id="file-drop"]')
    await dropColumn.getByRole('button', { name: /保留/ }).click()
    await expect.poll(() => recommended, { timeout: 5_000 }).toContainEqual({
      fileId: 'file-drop',
      method: 'POST',
      taskId: 'scan-1',
    })
    // 非保留版本默认勾选清理；先预览计划，确认前不改动文件
    await expect(dropColumn.locator('.file-check')).toBeChecked()
    await drawer.getByRole('button', { name: '预览清理…' }).click()
    await expect
      .poll(() => cleanPayloads, { timeout: 5_000 })
      .toContainEqual({
        file_ids: ['file-drop'],
        action: 'trash',
        local_action: 'quarantine',
        task_id: 'scan-1',
      })
    await expect(drawer.getByRole('heading', { name: '清理预览' })).toBeVisible()
    await expect(drawer.locator('.pv-row[data-file-id="file-drop"]')).toContainText('移入 115 回收站')
    expect(cleanPayloads).not.toContainEqual({ plan_id: 'plan-e2e' })
    await drawer.getByRole('button', { name: '清理 1 个文件' }).click()
    await expect.poll(() => cleanPayloads, { timeout: 5_000 }).toContainEqual({ plan_id: 'plan-e2e' })
    await expect(page.getByText('已清理 1 个文件')).toBeVisible({ timeout: 5_000 })
    await drawer.getByRole('button', { name: '关闭' }).click()
    await expect(page.locator('.drawer')).toHaveCount(0)

    // 规则模板已从设置 tab 迁入重复清理工具栏的「规则」弹窗
    await page.locator('[data-act="open-rules"]').click()
    const rulesModal = page.locator('#ruleTemplatesModal')
    await expect(rulesModal).toBeVisible()
    await expect(rulesModal.getByText('安全模式')).toBeVisible({ timeout: 10_000 })
    await rulesModal
      .locator('.template-card[data-name="safe"]')
      .getByRole('button', { name: '应用' })
      .click()
    await expect.poll(() => templateActivations, { timeout: 5_000 }).toContain('safe')
    await expect(rulesModal.locator('.template-card[data-name="safe"]')).toHaveClass(/is-active/)
    await expect(rulesModal.locator('.template-card[data-name="safe"]')).toContainText('当前')
    await expect(
      rulesModal
        .locator('.template-card[data-name="safe"]')
        .getByRole('button', { name: '已生效' }),
    ).toBeDisabled()
    await rulesModal
      .locator('.template-card[data-name="custom"]')
      .getByRole('button', { name: '删除' })
      .click()
    await expect(page.getByRole('heading', { name: /删除模板/ })).toBeVisible()
    const deleteTemplateModal = page.locator('.modal').filter({ hasText: '删除模板' })
    await deleteTemplateModal.getByRole('button', { name: '删除', exact: true }).click()
    await expect.poll(() => templateDeletes, { timeout: 5_000 }).toContain('custom')
    await expect(rulesModal.locator('.template-card[data-name="custom"]')).toHaveCount(0)
    await expect(deleteTemplateModal).toBeHidden({ timeout: 5_000 })
  })
})
