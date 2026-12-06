import { expect, test, type Page } from '@playwright/test'
import type { ConfigView } from '../../src/types/media'
import { authAndMock } from './helpers'
import { defaultConfig, mockNativeMedia, type NativeMediaMock } from './media-helpers'
import { mockSubscriptions } from './subscription-helpers'
import { makeCapabilities } from '../fixtures/media/jobs'
import { makeMediaConfig } from '../fixtures/media/settings'

// 订阅设置（PATCH /config）和 TMDB 智能目录（PUT /organization/legacy-rules）共用全局配置的版本号

async function setup(page: Page): Promise<NativeMediaMock> {
  await authAndMock(page)
  const media = await mockNativeMedia(page)
  media.config = {
    ...defaultConfig(),
    values: { ...defaultConfig().values, ...makeMediaConfig() },
  } as ConfigView
  media.smartDirs = {
    日韩剧: {
      media_types: ['tv'],
      path: '剧集/日韩',
      priority: 1,
      conditions: { origin_country: 'JP,KR' },
      rename_template: 'tv_plex',
    },
    电影: { media_types: ['movie'], path: '电影', priority: 5 },
  }
  await mockSubscriptions(page)
  await page.route('**/api/media/capabilities*', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        data: makeCapabilities({
          search_sources: {
            tg_public: { available: true, reason: null, actions: [] },
            pansou: { available: true, reason: null, actions: [] },
          },
        }),
      }),
    }),
  )
  return media
}

const writesTo = (media: NativeMediaMock, method: string, path: string) =>
  media.writes.filter((w) => w.method === method && w.path === path)

test('订阅设置：只提交改了的字段，保存后的来源提醒写在「搜索」里', async ({ page }) => {
  const media = await setup(page)
  media.configWarnings = [{ source: 'tg_public', code: 'SEARCH_CHANNEL_UNAVAILABLE' }]
  await page.goto('/admin/subscriptions/settings')
  await page.locator('[data-sources="custom"]').click()
  await page.locator('[data-test="settings-save"]').click()
  await expect(page.locator('[data-test="save-warnings"]')).toHaveText(
    'TG 公开频道：频道没配好，跳过了',
  )
  const [write] = writesTo(media, 'PATCH', '/config')
  const body = write.body as { expected_revision: number; patch: Record<string, unknown> }
  expect(body.expected_revision).toBe(7)
  expect(body.patch).toEqual({ subscription_defaults: { search_sources: ['tg_public', 'pansou'] } })
  await expect(page.locator('[data-test="settings-dirty"]')).toHaveText('没有改动')
})

test('订阅设置：同一项被别处改过，说明冲突，可以按新版本保存我的修改', async ({ page }) => {
  const media = await setup(page)
  await page.goto('/admin/subscriptions/settings')
  await page.locator('[data-sources="off"]').click()
  // 另一个标签页刚改了同一项
  const values = JSON.parse(JSON.stringify(media.config.values))
  values.subscription_defaults.search_sources = ['pansou']
  media.config = { ...media.config, revision: 8, values }
  await page.locator('[data-test="settings-save"]').click()
  const conflict = page.locator('.m-conflict')
  await expect(conflict).toBeVisible()
  await conflict.locator('[data-action="overwrite"]').click()
  await expect(conflict).toBeHidden()
  const patches = writesTo(media, 'PATCH', '/config').map(
    (w) => (w.body as { expected_revision: number }).expected_revision,
  )
  expect(patches).toEqual([7, 8])
  expect(
    (media.config.values as { subscription_defaults: { search_sources: unknown } })
      .subscription_defaults.search_sources,
  ).toEqual([])
})

test('TMDB 智能目录：新增一条带条件的规则，再改一条的目录，都整表保存', async ({ page }) => {
  const media = await setup(page)
  await page.goto('/admin/subscriptions/smart-dirs')
  await expect(page.locator('[data-rule]')).toHaveCount(2)
  await expect(page.locator('[data-rule="日韩剧"]')).toContainText('起源地区：日本、韩国')

  await page.locator('[data-action="add"]').click()
  await page.locator('[data-field="name"]').fill('动漫')
  await page.locator('[data-field="path"]').fill('动漫')
  await page.locator('[data-test="add-condition"]').selectOption('genre_ids')
  const include = page.locator('[data-condition="genre_ids"] [data-side="include"] input')
  await include.fill('动画')
  await include.press('Enter')
  await page.locator('[data-action="save-rule"]').click()
  await expect(page.locator('[data-rule="动漫"]')).toContainText('类型：动画')

  await page.locator('[data-rule="电影"] [data-action="edit"]').click()
  await page.locator('[data-field="path"]').fill('电影/全部')
  await page.locator('[data-action="save-rule"]').click()
  await expect(page.locator('[data-rule="电影"]')).toContainText('电影/全部')

  const puts = writesTo(media, 'PUT', '/organization/legacy-rules').map(
    (w) => w.body as { expected_revision: number; tmdbDirectoryConfig: Record<string, unknown> },
  )
  expect(puts.map((b) => b.expected_revision)).toEqual([7, 8])
  expect(Object.keys(puts[0].tmdbDirectoryConfig)).toEqual(['日韩剧', '电影', '动漫'])
  expect(puts[0].tmdbDirectoryConfig.动漫).toMatchObject({
    media_types: ['movie', 'tv'],
    path: '动漫',
    priority: 6,
    conditions: { genre_ids: '16' },
  })
  // 改了目录的那条只改目录；没动的那条原样带回
  expect(puts[1].tmdbDirectoryConfig.电影).toEqual({
    media_types: ['movie'],
    path: '电影/全部',
    priority: 5,
  })
  expect(puts[1].tmdbDirectoryConfig.日韩剧).toEqual(media.smartDirs.日韩剧)
})

test('TMDB 智能目录：别处刚存了订阅设置（版本变了、规则没变），自动按新版本再存', async ({
  page,
}) => {
  const media = await setup(page)
  await page.goto('/admin/subscriptions/smart-dirs')
  await expect(page.locator('[data-rule]')).toHaveCount(2)
  media.config = { ...media.config, revision: 9 }
  await page.locator('[data-rule="电影"] [data-action="remove"]').click()
  await page.getByRole('dialog').getByRole('button', { name: '删除', exact: true }).click()
  await expect(page.locator('[data-rule]')).toHaveCount(1)
  const revisions = writesTo(media, 'PUT', '/organization/legacy-rules').map(
    (w) => (w.body as { expected_revision: number }).expected_revision,
  )
  expect(revisions).toEqual([7, 9])
  expect(Object.keys(media.smartDirs)).toEqual(['日韩剧'])
})
