import { expect, test, type Page } from '@playwright/test'
import { authAndMock } from './helpers'
import { mockNativeMedia, type NativeMediaMock } from './media-helpers'
import { mockStrm, type StrmMock } from './strm-helpers'
import { makeStrmProfile } from '../fixtures/media/subscriptions'
import { makeArtifact, makeReceivedCopy, makeStrmTask } from '../fixtures/media/strm'

// STRM 页：任务（新建 / 编辑 / 运行）、产物（筛选、换授权）、分享播放（撤销）、设置（三块各自保存）

const TASK = makeStrmTask({
  task_id: 't1',
  name: '115 电影',
  path_mappings: [
    { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/movies', enabled: true },
    { mapping_id: 'm2', cloud_root_id: '77', output_root: '/strm/docs', enabled: false },
  ],
})

async function setup(
  page: Page,
  init: Parameters<typeof mockStrm>[2] = {},
): Promise<{ media: NativeMediaMock; strm: StrmMock }> {
  await authAndMock(page)
  const media = await mockNativeMedia(page)
  const strm = await mockStrm(page, media, { tasks: [TASK], ...init })
  return { media, strm }
}
const writes = (strm: StrmMock, method: string, path: string) =>
  strm.writes.filter((w) => w.method === method && w.path === path)

test('STRM 任务：新建一个任务，填名称和输出目录就能保存，列表多一条', async ({ page }) => {
  const { strm } = await setup(page)
  await page.goto('/admin/strm')
  await expect(page.locator('[data-task="t1"]')).toContainText('115 电影')
  await page.locator('.st-head [data-action="new-task"]').click()
  const editor = page.locator('[data-test="strm-task-editor"]')
  await expect(editor).toBeVisible()
  await editor.locator('[data-field="name"]').fill('115 剧集')
  await editor.locator('[data-mapping="m1"] [data-field="output_root"]').fill('/strm/tv')
  await page.locator('[data-action="save-task"]').click()
  await expect(editor).toBeHidden()
  const [create] = writes(strm, 'POST', '/strm-tasks')
  expect(create.body).toMatchObject({
    name: '115 剧集',
    binding_id: 'binding_115',
    base_url: '',
    path_mappings: [
      { mapping_id: 'm1', cloud_root_id: '2345', output_root: '/strm/tv', enabled: true },
    ],
  })
  await expect(page.locator('[data-task="strm_task_new_1"]')).toContainText('115 剧集')
})

test('STRM 任务：编辑只交改过的字段；改了播放地址提醒跑修复；映射单独跑全量', async ({ page }) => {
  const { strm } = await setup(page)
  await page.goto('/admin/strm')
  await page.locator('[data-task="t1"] [data-action="edit"]').click()
  const editor = page.locator('[data-test="strm-task-editor"]')
  await editor.locator('[data-field="base_url"]').fill('http://192.168.1.20:8000')
  await expect(editor.locator('[data-test="url-changed"]')).toContainText('「修复」')
  await page.locator('[data-action="save-task"]').click()
  await expect(editor).toBeHidden()
  const [patch] = writes(strm, 'PATCH', '/strm-tasks/t1')
  expect(patch.body).toEqual({ expected_revision: 3, base_url: 'http://192.168.1.20:8000' })
  await page.locator('[data-mapping="m1"] [data-action="full"]').click()
  await expect
    .poll(() => writes(strm, 'POST', '/strm-profiles/p_t1_m1/runs').map((w) => w.body))
    .toEqual([{ expected_revision: 4, mode: 'full' }])
  // 关着的映射不能全量
  await expect(page.locator('[data-mapping="m2"] [data-action="full"]')).toBeDisabled()
})

test('STRM 产物：从任务的产物数点过去按配置筛，换授权先确认', async ({ page }) => {
  const { strm } = await setup(page, {
    artifacts: [
      makeArtifact({
        artifact_id: 'a1',
        profile_id: 'p_t1_m1',
        relative_path: 'Dune (2021)/Dune (2021).strm',
      }),
      makeArtifact({ artifact_id: 'a2', profile_id: 'p_other', relative_path: 'Other.strm' }),
    ],
  })
  await page.goto('/admin/strm')
  await page.locator('[data-mapping="m1"] [data-test="artifact-count"]').click()
  await expect(page).toHaveURL(/\/admin\/strm\/artifacts\?profile=p_t1_m1$/)
  const rows = page.locator('[data-artifact]')
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText('Dune (2021)/Dune (2021).strm')
  await expect(rows.first()).toContainText('115 电影 · 映射 1')
  await rows.first().locator('[data-action="rotate"]').click()
  await page.getByRole('button', { name: '换授权', exact: true }).last().click()
  await expect
    .poll(() => writes(strm, 'POST', '/artifacts/a1/playback-grants/rotate').length)
    .toBe(1)
  await expect(rows.first()).toContainText('文件不见了')
})

test('分享播放：最近接收列出来，撤销授权先确认', async ({ page }) => {
  const { strm } = await setup(page, {
    receives: [makeReceivedCopy({ copy_id: 'c1', source_id: 's1', name: 'Show.S01E01.mkv' })],
  })
  await page.goto('/admin/strm/share-playback')
  const row = page.locator('[data-copy="c1"]')
  await expect(row).toContainText('Show.S01E01.mkv')
  await row.locator('[data-action="revoke"]').click()
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  await expect.poll(() => writes(strm, 'DELETE', '/share-playback/grants/s1').length).toBe(1)
})

test('STRM 设置：默认值和参数名各自保存，版本号接着用', async ({ page }) => {
  const { media, strm } = await setup(page)
  await page.goto('/admin/strm/settings')
  const defaults = page.locator('[data-section="strm"]')
  await defaults.locator('[data-field="base_url"]').fill('http://10.0.0.3:8000')
  await defaults.locator('[data-play-mode="proxy"]').check()
  await defaults.locator('[data-action="save-strm"]').click()
  await expect(defaults.locator('[data-action="save-strm"]')).toHaveText('没有改动')
  const patch = media.writes.find((w) => w.method === 'PATCH' && w.path === '/config')
  expect(patch?.body).toEqual({
    expected_revision: 7,
    patch: { strm: { base_url: 'http://10.0.0.3:8000', play_mode: 'proxy' } },
  })
  const params = page.locator('[data-section="params"]')
  await params.locator('[data-param="file_id"] input').fill('fid')
  await params.locator('[data-action="save-params"]').click()
  await expect(params.locator('[data-action="save-params"]')).toHaveText('没有改动')
  expect(writes(strm, 'PUT', '/config-tools/strm-url-params').map((w) => w.body)).toEqual([
    { expected_revision: 8, parameters: { file_id: 'fid' } },
  ])
})

test('其他生成配置：订阅单独建的 profile 列在任务下面', async ({ page }) => {
  await setup(page, {
    loose: [makeStrmProfile({ profile_id: 'p9', name: '订阅 STRM', mapping_set_id: null })],
  })
  await page.goto('/admin/strm')
  await expect(page.locator('[data-test="loose-profiles"] [data-profile="p9"]')).toContainText(
    '不属于任何任务（例如订阅用的）',
  )
})
