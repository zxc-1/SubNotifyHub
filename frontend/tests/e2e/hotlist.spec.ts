import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

const MOCK_SUB = {
  chat_id: 123456,
  list_key: 'douban_movie_top250',
  url: 'https://movie.douban.com/top250',
  mode: 'incremental' as const,
  sub_policy: 'paged' as const,
  filters: null,
  created_at: Date.now() / 1000,
}

const MOCK_SNAPSHOT = {
  last_success_ts: Date.now() / 1000,
  last_items: [],
  recent_error_count: 0,
}

test.describe('admin_hotlist 业务流程', () => {
  test('订阅列表渲染：MySubsPage 显示 mock 提供的订阅卡片', async ({ page }) => {
    await authAndMock(page)

    // 覆盖 /hotlist/list 返回一条订阅（直接 payload，不走 envelope）
    await page.route('**/admin/api/hotlist/list', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          builtins: [],
          subscriptions: [MOCK_SUB],
          snapshots: { douban_movie_top250: MOCK_SNAPSHOT },
          ignore_counts: {},
          pref_chat_id: 123456,
          default_rules: {},
        }),
      })
    })

    await page.goto('/admin/hotlist', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.media-tabs-primary')).toBeVisible({ timeout: 10_000 })

    // 订阅货架（SubShelf，根节点 class sub-card）：默认会话显示成「默认会话」，悬停看 Chat ID；快照按 list_key 取
    await expect(page.locator('.sub-card')).toHaveCount(1)
    const meta = page.locator('.sub-card .sub-card-meta')
    await expect(meta).toContainText('默认会话')
    await expect(meta.getByTitle('Chat ID 123456')).toBeVisible()
    await expect(page.locator('.sub-card')).toHaveAttribute('data-state', 'ok')
  })

  test('删除订阅：更多菜单 → 删除订阅 → 确认对话框 → POST /hotlist/delete 拦截 body', async ({
    page,
  }) => {
    await authAndMock(page)

    await page.route('**/admin/api/hotlist/list', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          builtins: [],
          subscriptions: [MOCK_SUB],
          snapshots: { douban_movie_top250: MOCK_SNAPSHOT },
          ignore_counts: {},
          pref_chat_id: 123456,
          default_rules: {},
        }),
      })
    })

    let deletePayload: unknown = null
    await page.route('**/admin/api/hotlist/delete', async (route) => {
      if (route.request().method() === 'POST') {
        deletePayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { ok: true } }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/hotlist', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.sub-card')).toHaveCount(1, { timeout: 10_000 })

    // 删除收在货架右上角的「更多操作」菜单里
    await page.locator('.sub-card').getByRole('button', { name: /^更多操作/ }).click()
    await page.getByRole('menuitem', { name: '删除订阅' }).click()

    // ConfirmDialog 弹出
    await expect(page.getByRole('heading', { name: '删除订阅' })).toBeVisible()
    await page.getByRole('button', { name: '删除', exact: true }).click()

    // POST 拦截到 + body 正确
    await expect.poll(() => deletePayload, { timeout: 5_000 }).not.toBeNull()
    expect(deletePayload).toMatchObject({
      chat_id: 123456,
      list_key: 'douban_movie_top250',
    })

    // 成功 toast
    await expect(page.getByText('已删除')).toBeVisible({ timeout: 5_000 })
  })
})
