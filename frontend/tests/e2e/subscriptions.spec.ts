import { test, expect, type Page } from '@playwright/test'
import { authAndMock } from './helpers'
import { mockNativeMedia } from './media-helpers'
import { mockSubscriptions } from './subscription-helpers'
import { makeItem, makeMovieSubscription, makeSubscription } from '../fixtures/media/subscriptions'
import type { SubscriptionView } from '../../src/types/media'

// 订阅页对着假的原生媒体后端走一遍：列表进详情、新建（成功 / 已有同一部作品）、保存时别处先改了。

const ITEMS = {
  sub_1: [
    makeItem(),
    makeItem({
      episode: 2,
      acquisition_state: 'wanted',
      artifact_state: 'not_requested',
      file_id: null,
      artifact_id: null,
      verified_at: null,
    }),
  ],
}

async function setup(page: Page, subs: SubscriptionView[]) {
  await authAndMock(page)
  await mockNativeMedia(page)
  return mockSubscriptions(page, { subs, items: ITEMS })
}

/** 新建抽屉：搜剧集、选第一条结果、订全部季，停在第 3 步 */
async function pickBreakingBad(page: Page) {
  await page.locator('[data-test="new"]').click()
  await expect(page).toHaveURL(/new=1/)
  const form = page.locator('[data-test="search-form"]')
  await form.locator('[data-search-type="tv"]').click()
  await form.locator('[data-field="query"]').fill('绝命毒师')
  await form.locator('[data-test="search"]').click()
  await page.locator('[data-work="tv:1396"]').click()
  await page.locator('[data-test="next"]').click()
  await expect(page.locator('[data-test="submit"]')).toBeEnabled()
}

test.describe('原生订阅', () => {
  test('列表进详情再回来：卡片、季集、标签页', async ({ page }) => {
    await setup(page, [makeSubscription(), makeMovieSubscription()])
    await page.goto('/admin/subscriptions', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.media-tabs-primary [aria-current="page"]')).toHaveText('订阅')
    await expect(page.locator('[data-subscription]')).toHaveCount(2)

    await page.locator('[data-subscription="sub_1"]').click()
    await expect(page).toHaveURL(/\/admin\/subscriptions\/sub_1$/)
    await expect(page.locator('h1.sh-title')).toHaveText('绝命毒师')
    await expect(page.locator('[data-cell="1-1"]')).toBeVisible()
    await expect(page.locator('[data-cell="1-2"]')).toBeVisible()

    await page.locator('[data-tab="runs"]').click()
    await expect(page).toHaveURL(/tab=runs/)
    await expect(page.locator('[data-tab="runs"]')).toHaveAttribute('aria-selected', 'true')

    // 切标签页用 replace，后退一步就回到列表
    await page.goBack()
    await expect(page).toHaveURL(/\/admin\/subscriptions$/)
    await expect(page.locator('[data-subscription]')).toHaveCount(2)
  })

  test('新建：三步走完，带幂等键提交，进新订阅的详情', async ({ page }) => {
    const mock = await setup(page, [makeMovieSubscription()])
    await page.goto('/admin/subscriptions', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-subscription]')).toHaveCount(1)
    await pickBreakingBad(page)
    await page.locator('[data-test="submit"]').click()

    await expect(page).toHaveURL(/\/admin\/subscriptions\/sub_1396$/)
    await expect(page.locator('h1.sh-title')).toHaveText('绝命毒师')
    await expect(page.getByText('已创建订阅：绝命毒师，第一轮已进了队列')).toBeVisible()

    const creates = mock.writes.filter((w) => w.method === 'POST' && w.path === '/subscriptions')
    expect(creates).toHaveLength(1)
    expect(creates[0].key).toBeTruthy()
    expect(creates[0].body).toMatchObject({
      media_type: 'tv',
      tmdb_id: 1396,
      title: '绝命毒师',
      target: { binding_id: 'binding_115', root_id: '2345' },
      selection: { mode: 'all', seasons: [], include_specials: false },
      lifecycle: 'active',
      run_immediately: true,
      strm_profile_id: 'profile_1',
    })
  })

  test('新建时已有同一部作品：说明原因，给出打开已有订阅的链接', async ({ page }) => {
    const mock = await setup(page, [makeSubscription()])
    mock.reply = (write) =>
      write.method === 'POST' && write.path === '/subscriptions'
        ? {
            status: 409,
            data: {
              code: 'SUBSCRIPTION_EXISTS',
              message: '这部作品已经有订阅了',
              details: { existing_id: 'sub_1' },
            },
          }
        : undefined
    await page.goto('/admin/subscriptions', { waitUntil: 'domcontentloaded' })
    await pickBreakingBad(page)
    await page.locator('[data-test="submit"]').click()

    const error = page.locator('[data-test="submit-error"]')
    await expect(error).toContainText('已经有同样的订阅')
    await error.getByRole('link', { name: '打开已有的订阅' }).click()
    await expect(page).toHaveURL(/\/admin\/subscriptions\/sub_1$/)
    await expect(page.locator('h1.sh-title')).toHaveText('绝命毒师')
    expect(mock.writes.filter((w) => w.method === 'POST')).toHaveLength(1)
  })

  test('保存时别处先改了：草稿留着，列出别处改的，按新版本保存不冲掉别处的改动', async ({
    page,
  }) => {
    const mock = await setup(page, [makeSubscription()])
    await page.goto('/admin/subscriptions/sub_1?tab=edit', { waitUntil: 'domcontentloaded' })
    const name = page.locator('[data-field="display_name"]')
    await name.fill('老白的剧')
    await expect(page.locator('[data-tab="edit"] [aria-label="有没保存的修改"]')).toBeVisible()

    // 点保存之前，别处把定时改了（版本 3 → 4）
    let interfered = false
    mock.reply = (write, m) => {
      if (write.method !== 'PATCH' || interfered) return undefined
      interfered = true
      const current = m.subs.get('sub_1') as SubscriptionView
      m.subs.set('sub_1', {
        ...current,
        revision: 4,
        schedule: { ...current.schedule, cron: '0 3 * * *' },
      })
      return undefined
    }
    await page.locator('[data-action="save"]').click()

    const conflict = page.locator('.m-conflict')
    await expect(conflict).toContainText('已被其他操作修改')
    await expect(conflict).toContainText('定时运行')
    await expect(name).toHaveValue('老白的剧')

    await conflict.locator('[data-action="overwrite"]').click()
    await expect(page.getByText('已保存', { exact: true })).toBeVisible()
    await expect(conflict).toHaveCount(0)
    await expect(page.locator('h1.sh-title')).toHaveText('老白的剧')

    const patches = mock.writes.filter((w) => w.method === 'PATCH')
    expect(patches.map((w) => w.body)).toEqual([
      { expected_revision: 3, display_name: '老白的剧' },
      { expected_revision: 4, display_name: '老白的剧' },
    ])
    expect(patches[0].key).toBeTruthy()
    expect(patches[1].key).toBeTruthy()
    expect(patches[1].key).not.toBe(patches[0].key)
    expect(mock.subs.get('sub_1')).toMatchObject({
      revision: 5,
      display_name: '老白的剧',
      schedule: { cron: '0 3 * * *' },
    })
  })
})
