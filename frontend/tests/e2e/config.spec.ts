import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_config 业务流程', () => {
  test('修改字段 → DirtyDock 出现 → DiffModal 预览 → 确认保存 → POST 拦截校验 body', async ({
    page,
  }) => {
    await authAndMock(page)

    // 拦截 POST /admin/api/config/save，断言 body 形态并返回成功
    let savedPayload: unknown = null
    await page.route('**/admin/api/config/save', async (route) => {
      if (route.request().method() === 'POST') {
        savedPayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: {} }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '集成总线' })).toBeVisible({
      timeout: 10_000,
    })

    // EmbyPanel 默认渲染——填 emby_base_url 触发 dirty
    const baseUrlInput = page.locator('#settings_emby_base_url')
    await baseUrlInput.fill('http://test-emby:8096')
    await baseUrlInput.blur()

    // DirtyDock 出现（#dirtyDock + "1项未保存"，legacy DOM）
    await expect(page.locator('#dirtyDock').filter({ hasText: '1项未保存' })).toBeVisible({
      timeout: 5_000,
    })

    // 点 DirtyDock 的保存触发 DiffModal
    await page.locator('#dirtyDock [data-action="save-config"]').click()
    await expect(page.getByRole('heading', { name: '未保存的变更' })).toBeVisible()

    // DiffModal 显示 1 处变更（.diff-row + .diff-val.new）
    await expect(page.locator('.diff-row')).toHaveCount(1)
    await expect(page.locator('.diff-val.new').first()).toContainText('http://test-emby:8096')

    // 点 #btnDiffApply 确认保存
    await page.locator('#btnDiffApply').click()

    // POST body 应是 { settings: { emby_base_url: 'http://test-emby:8096' } }
    await expect.poll(() => savedPayload, { timeout: 5_000 }).not.toBeNull()
    expect(savedPayload).toMatchObject({
      settings: { emby_base_url: 'http://test-emby:8096' },
    })

    // 保存成功 toast
    await expect(page.getByText(/已保存\s*1\s*处变更/)).toBeVisible({ timeout: 5_000 })
  })

  test('放弃未保存的变更：confirm → discard → DirtyDock 消失', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '集成总线' })).toBeVisible({
      timeout: 10_000,
    })

    await page.locator('#settings_emby_base_url').fill('http://temp:8096')
    await expect(page.locator('#dirtyDock')).toHaveClass(/is-visible/, {
      timeout: 5_000,
    })

    await page.locator('#dirtyDock [data-action="discard"]').click()
    // ConfirmDialog 弹出
    await expect(page.getByRole('heading', { name: '放弃未保存的更改？' })).toBeVisible()
    await page.getByRole('button', { name: '放弃改动' }).click()

    // DirtyDock 消失（is-visible class 脱落）
    await expect(page.locator('#dirtyDock')).not.toHaveClass(/is-visible/, {
      timeout: 5_000,
    })
    // 字段被还原为初始空值
    await expect(page.locator('#settings_emby_base_url')).toHaveValue('')
  })

  test('Emby 测试连接：拦截 POST /config/test/emby 校验 body 与成功响应', async ({ page }) => {
    await authAndMock(page)

    let testPayload: unknown = null
    await page.route('**/admin/api/config/test/emby', async (route) => {
      if (route.request().method() === 'POST') {
        testPayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { server: { server_name: 'TestEmby' } },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '集成总线' })).toBeVisible({
      timeout: 10_000,
    })

    await page.locator('#settings_emby_base_url').fill('http://test-emby:8096')
    await page.locator('#settings_emby_api_key').fill('test-api-key')

    await page.getByRole('button', { name: '测试连接' }).click()

    await expect.poll(() => testPayload, { timeout: 5_000 }).not.toBeNull()
    expect(testPayload).toMatchObject({
      url: 'http://test-emby:8096',
      key: 'test-api-key',
    })

    // 成功 toast 显示 server_name
    await expect(page.getByText(/Emby 连接成功.*TestEmby/)).toBeVisible({ timeout: 5_000 })
  })
})
