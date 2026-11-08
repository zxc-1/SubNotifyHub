import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

const BUILTIN = {
  key: 'douban_movie_weekly',
  title: '豆瓣电影一周口碑榜',
  url: 'https://m.douban.com/subject_collection/movie_weekly_best/',
}

const SUB = {
  chat_id: 123456,
  list_key: BUILTIN.key,
  url: BUILTIN.url,
  mode: 'incremental' as const,
  sub_policy: 'paged' as const,
  filters: null,
  created_at: Date.now() / 1000,
}

function listPayload(subscribed = false) {
  return {
    builtins: [BUILTIN],
    subscriptions: subscribed ? [SUB] : [],
    snapshots: {},
    ignore_counts: {},
    pref_chat_id: 123456,
    default_rules: { min_rating: 7.5 },
  }
}

test.describe('admin_hotlist 缺口交互', () => {
  test('内置榜单可快速订阅并可确认取消订阅', async ({ page }) => {
    await authAndMock(page)

    let subscribed = false
    let addPayload: unknown = null
    let deletePayload: unknown = null

    await page.route('**/admin/api/hotlist/list', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(listPayload(subscribed)),
      })
    })
    await page.route('**/admin/api/hotlist/add', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      addPayload = JSON.parse(route.request().postData() ?? '{}')
      subscribed = true
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: {} }),
      })
    })
    await page.route('**/admin/api/hotlist/delete', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      deletePayload = JSON.parse(route.request().postData() ?? '{}')
      subscribed = false
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: {} }),
      })
    })

    await page.goto('/admin/hotlist/builtins', { waitUntil: 'domcontentloaded' })
    await expect(page.getByText('豆瓣电影一周口碑榜')).toBeVisible({ timeout: 10_000 })

    await page
      .locator('.builtin-card', { hasText: BUILTIN.title })
      .getByRole('button', { name: '订阅', exact: true })
      .click()
    await expect
      .poll(() => addPayload, { timeout: 5_000 })
      .toMatchObject({
        chat_id: 123456,
        list_key: BUILTIN.key,
        url: BUILTIN.url,
        filters: { auto_rules: { min_rating: 7.5 }, notify_new_items: true },
      })
    await expect(page.getByText('订阅成功')).toBeVisible({ timeout: 5_000 })
    await expect(page.getByText('已订阅')).toBeVisible({ timeout: 5_000 })

    await page
      .locator('.builtin-card', { hasText: BUILTIN.title })
      .getByRole('button', { name: '取消订阅', exact: true })
      .click()
    const unsubscribeModal = page.locator('.modal').filter({ hasText: '取消订阅' })
    await expect(unsubscribeModal).toBeVisible()
    await unsubscribeModal.getByRole('button', { name: '取消订阅', exact: true }).click()
    await expect
      .poll(() => deletePayload, { timeout: 5_000 })
      .toMatchObject({
        chat_id: 123456,
        list_key: BUILTIN.key,
      })
    await expect(page.getByText('已取消订阅')).toBeVisible({ timeout: 5_000 })
  })

  test('我的订阅可以用链接添加订阅，失败时弹窗保留并提示', async ({ page }) => {
    await authAndMock(page)

    const addPayloads: unknown[] = []
    let failNext = true
    await page.route('**/admin/api/hotlist/list', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(listPayload(false)),
      })
    })
    await page.route('**/admin/api/hotlist/add', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      addPayloads.push(JSON.parse(route.request().postData() ?? '{}'))
      if (failNext) {
        failNext = false
        return route.fulfill({
          status: 400,
          contentType: 'application/json',
          body: JSON.stringify({ success: false, error: { code: 'BAD_REQUEST', message: '无法识别的豆瓣链接' } }),
        })
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: null }),
      })
    })

    await page.goto('/admin/hotlist', { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: '链接订阅', exact: true }).click()

    // 只挂一份弹窗（id 不能重复）
    await expect(page.locator('#addSubModal')).toHaveCount(1)
    await expect(page.locator('#addSubChatId')).toHaveValue('123456')
    await page.locator('#addSubUrl').fill('https://m.douban.com/subject_collection/movie_showing/')

    await page.locator('#addSubModal').getByRole('button', { name: '添加', exact: true }).click()
    await expect(page.getByText(/添加失败/)).toBeVisible({ timeout: 5_000 })
    await expect(page.locator('#addSubModal')).toBeVisible()

    await page.locator('#addSubModal').getByRole('button', { name: '添加', exact: true }).click()
    await expect(page.getByText('添加成功')).toBeVisible({ timeout: 5_000 })
    await expect(page.locator('#addSubModal')).toHaveCount(0)
    expect(addPayloads).toHaveLength(2)
    expect(addPayloads[1]).toMatchObject({
      chat_id: 123456,
      url: 'https://m.douban.com/subject_collection/movie_showing/',
    })
  })

  test('默认规则编辑器改字段、放弃和保存', async ({ page }) => {
    await authAndMock(page)

    let savedRules: unknown = null
    await page.route('**/admin/api/hotlist/list', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ...listPayload(false), subscriptions: [SUB] }),
      })
    })
    await page.route('**/admin/api/hotlist/default-rules', async (route) => {
      if (route.request().method() !== 'PUT') return route.fallback()
      const body = JSON.parse(route.request().postData() ?? '{}')
      savedRules = body.rules
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { rules: body.rules } }),
      })
    })

    await page.goto('/admin/hotlist/defaults', { waitUntil: 'domcontentloaded' })
    // 三组字段一起展开，不再切换分组
    await expect(page.getByRole('heading', { level: 2, name: '质量门槛' })).toBeVisible({
      timeout: 10_000,
    })

    await page.locator('#dfMinRating').selectOption('8')
    await expect(page.locator('#hlDirtyDock')).toHaveClass(/is-visible/, { timeout: 5_000 })
    await expect(page.locator('#hlDirtyCount')).toHaveText('1')

    await page.getByRole('button', { name: '放弃' }).click()
    await expect(page.locator('#hlDirtyDock')).not.toHaveClass(/is-visible/, { timeout: 5_000 })
    await expect(page.locator('#dfMinRating')).toHaveValue('7.5')

    // 标题关键词：输入后回车成一个词
    await page.locator('#dfKwWhite').fill('科幻')
    await page.locator('#dfKwWhite').press('Enter')
    await expect(page.locator('#hlDirtyDock')).toHaveClass(/is-visible/, { timeout: 5_000 })
    await expect(page.locator('#hlDirtyCount')).toHaveText('1')

    await page.locator('#hlDirtyDock [data-action="save-defaults"]').click()
    await expect
      .poll(() => savedRules, { timeout: 5_000 })
      .toMatchObject({
        min_rating: 7.5,
        kw_white: ['科幻'],
      })
    await expect(page.getByText('默认规则已保存')).toBeVisible({ timeout: 5_000 })
  })
})
