import { test, expect } from '@playwright/test'
import { authAndMock, buttonsCoveredByToastClose, waitForEnterTransition } from './helpers'
import { defaultConfig, mockNativeMedia } from './media-helpers'
import { mockSubscriptions } from './subscription-helpers'
import { mockStrm } from './strm-helpers'
import { mockConfigNative } from './config-native-helpers'
import { makeRe0Account, makeRe0Authorization } from '../fixtures/media/integrations'
import { makeArtifact, makeStrmTask } from '../fixtures/media/strm'
import { makeJob } from '../fixtures/media/jobs'
import { makeMediaConfig } from '../fixtures/media/settings'
import type { ConfigView } from '../../src/types/media'
import {
  makeCandidate,
  makeItem,
  makeMovieSubscription,
  makeSearchSummary,
  makeStrmProfile,
  makeSubscription,
} from '../fixtures/media/subscriptions'

test.describe('mobile viewport smoke', () => {
  test('TopBar mobile drawer opens, navigates, and closes overlay', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })

    const nav = page.locator('#mainNav')
    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })
    await expect(nav).not.toHaveClass(/open/)

    await page.getByRole('button', { name: '切换导航菜单' }).click()
    await expect(nav).toHaveClass(/open/)
    await page.locator('#mainNav a[href="/admin/config"]').click()

    await expect(page).toHaveURL(/\/admin\/config/)
    await expect(nav).not.toHaveClass(/open/)
    await expect(page.getByRole('complementary', { name: '服务配置' })).toBeVisible({
      timeout: 10_000,
    })
  })

  test('Rapid task list and Dedup duplicates page remain operable on narrow screens', async ({
    page,
  }) => {
    await authAndMock(page)
    const tasks = Array.from({ length: 40 }, (_, i) => ({
      task_id: `task-${String(i).padStart(2, '0')}`,
      batch_id: null,
      parent_task_id: null,
      source_type: 'share_url',
      provider: '115',
      source_identity: `share-${i}`,
      source_path: `/mobile/${i}.mkv`,
      target_type: '115_normal',
      target_cid: '0',
      status: i % 3 === 0 ? 'rapiding' : 'success',
      transfer_mode: null,
      material_mode: null,
      source_stage: null,
      progress_bytes: i * 10,
      total_bytes: 1000,
      error_code: null,
      error_message: null,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    }))
    const status_counts = { rapiding: 14, success: 26 }
    const cursors: string[] = []
    // 与后端合同一致：status 逗号多值筛选、limit 截页、cursor 接着上一页、status_counts 按全量
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const url = new URL(route.request().url())
      const one = url.pathname.match(/\/tasks\/([^/]+)$/)
      if (one) {
        const task = tasks.find((t) => t.task_id === one[1])
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: task }),
        })
      }
      const wanted = new Set((url.searchParams.get('status') ?? '').split(',').filter(Boolean))
      const matched = tasks.filter((t) => !wanted.size || wanted.has(t.status))
      const cursor = url.searchParams.get('cursor')
      if (cursor) cursors.push(cursor)
      const start = cursor ? Number(cursor) : 0
      const limit = Number(url.searchParams.get('limit') ?? 50)
      const items = matched.slice(start, start + limit)
      const next_cursor = start + limit < matched.length ? String(start + limit) : null
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { items, next_cursor, status_counts } }),
      })
    })

    // 不再用虚拟列表：每区按页取数，最近完成一页 24 个，剩下的点「加载更多」
    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    const active = page.locator('[data-section="active"]')
    const done = page.locator('[data-section="done"]')
    await expect(active.locator('.rapid-task-card')).toHaveCount(14, { timeout: 10_000 })
    // 行内操作不被挤出：取消整个露在屏幕里（网格自动排位曾把操作列塞进 40px 的海报列，被列表裁掉大半）
    await expect(
      active.locator('.rapid-task-card').first().getByRole('button', { name: '取消' }),
    ).toBeInViewport({ ratio: 1 })
    await expect(done.locator('.rapid-task-card')).toHaveCount(24)
    await expect(done).toContainText('已显示 24 / 26')
    await done.getByRole('button', { name: '加载更多' }).click()
    await expect(done.locator('.rapid-task-card')).toHaveCount(26)
    await expect(done.getByRole('button', { name: '加载更多' })).toHaveCount(0)
    expect(cursors).toEqual(['24'])
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.goto('/admin/dedup', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.media-tabs-primary')).toBeVisible({ timeout: 10_000 })
    await expect(page.locator('#filterBar')).toBeVisible()
    await expect(page.locator('[data-act="open-rules"]')).toBeVisible()
  })

  test('Config rail and form remain reachable on narrow screens', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })

    await expect(page.getByRole('complementary', { name: '服务配置' })).toBeVisible({
      timeout: 10_000,
    })

    await expect(page.locator('.service-rail')).toBeVisible()
    await expect(page.locator('#workspace')).toBeVisible()
    await expect(page.locator('#settings_emby_base_url')).toBeVisible()

    const railBox = await page.locator('.service-rail').boundingBox()
    const workspaceBox = await page.locator('#workspace').boundingBox()
    expect(railBox).not.toBeNull()
    expect(workspaceBox).not.toBeNull()
    expect(workspaceBox?.y ?? 0).toBeGreaterThan(railBox?.y ?? 0)
  })
})

// 横向溢出量（>1px 视为出现了水平滚动条 / 内容溢出视口）。
async function horizontalOverflow(page: import('@playwright/test').Page): Promise<number> {
  return page.evaluate(() => {
    const doc = document.documentElement
    return Math.max(doc.scrollWidth - doc.clientWidth, document.body.scrollWidth - doc.clientWidth)
  })
}

const ULTRA_NARROW = { width: 320, height: 640 }
const LANDSCAPE = { width: 667, height: 375 }

test.describe('mobile ultra-narrow & landscape', () => {
  test('Shell + dashboard 在 320 超窄屏与横屏下不横向溢出，抽屉仍可用', async ({ page }) => {
    await authAndMock(page)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: /你的.*私人.*影视库/ })).toBeVisible({
      timeout: 10_000,
    })
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    // 横屏：抽屉导航仍要能开合并跳转
    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    const nav = page.locator('#mainNav')
    await page.getByRole('button', { name: '切换导航菜单' }).click()
    await expect(nav).toHaveClass(/open/)
    // 抽屉自身在横屏矮视口下不应把内容推到溢出
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await page.locator('#mainNav a[href="/admin/config"]').click()
    await expect(page).toHaveURL(/\/admin\/config/)
    await expect(nav).not.toHaveClass(/open/)
  })

  // 窄屏下品牌字放不下时要以「…」收尾，不能在字母中间硬切（.brand-title 是 flex 时 text-overflow 不生效）
  test('顶栏品牌字在 320 / 390 宽放不下时以省略号截断', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' })
    const title = page.locator('.brand-title')
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 700 })
      await expect(title).toBeVisible({ timeout: 10_000 })
      const m = await title.evaluate((el) => {
        const s = getComputedStyle(el)
        return {
          clipped: el.scrollWidth > el.clientWidth + 1,
          display: s.display,
          overflow: s.textOverflow,
        }
      })
      if (!m.clipped) continue
      expect(m.overflow, `${width} 宽品牌字被截断但没有省略号`).toBe('ellipsis')
      expect(
        m.display,
        `${width} 宽 .brand-title 为 ${m.display}，text-overflow 不会生效`,
      ).not.toMatch(/flex/)
    }
  })

  test('Rapid 秒传页在 320 超窄屏下不横向溢出且任务卡渲染', async ({ page }) => {
    await authAndMock(page)
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: Array.from({ length: 12 }, (_, i) => ({
              task_id: `task-${i}`,
              batch_id: null,
              parent_task_id: null,
              source_type: 'share_url',
              provider: '115',
              source_identity: `share-${i}`,
              // 超长无空格文件名：最容易撑破窄屏的场景
              source_path: `/mobile/超长文件名占位String.Without.Spaces.${i}.S01E0${i}.2160p.WEB-DL.x265.HEVC.mkv`,
              target_type: '115_normal',
              target_cid: '0',
              status: i % 3 === 0 ? 'rapiding' : 'success',
              transfer_mode: null,
              material_mode: null,
              source_stage: null,
              progress_bytes: i * 10,
              total_bytes: 1000,
              error_code: null,
              error_message: null,
              created_at: '2026-01-01T00:00:00Z',
              updated_at: '2026-01-01T00:00:00Z',
            })),
            next_cursor: null,
          },
        }),
      })
    })

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.rapid-task-card').first()).toBeVisible({ timeout: 10_000 })
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    const firstActive = page.locator('[data-section="active"] .rapid-task-card').first()
    await expect(firstActive.getByRole('button', { name: '取消' })).toBeInViewport({ ratio: 1 })
  })

  test('Crawler 海报墙在 320 超窄屏与横屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/crawler', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('heading', { level: 1, name: '海报墙' })).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('#searchInput')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
  })

  test('Crawler 任务页在 320 超窄屏与横屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/crawler/tasks', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-test="tasks-bento"]')).toBeVisible({ timeout: 10_000 })
    await expect(page.locator('#btnNewTask')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
  })

  test('Hotlist 媒体管理在 320 超窄屏与横屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/hotlist', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.media-tabs-primary')).toBeVisible({ timeout: 10_000 })
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
  })

  test('Config 配置页在 320 超窄屏与横屏下可完整操作', async ({ page }) => {
    await authAndMock(page)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })
    await expect(page.locator('#settings_emby_base_url')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    for (const name of ['重新加载配置', '导入配置', '导出配置']) {
      const box = await page.getByRole('button', { name }).boundingBox()
      expect(box?.width ?? 0).toBeGreaterThanOrEqual(44)
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44)
    }

    // 服务选择不能仅靠一条窄小的横向滚动带：窄屏下 10 个服务应当全部在布局中可达。
    const railList = page.locator('.rail-list')
    await expect
      .poll(
        () =>
          railList.evaluate((el) =>
            Math.max(el.scrollWidth - el.clientWidth, el.scrollHeight - el.clientHeight),
          ),
        { timeout: 5_000 },
      )
      .toBeLessThanOrEqual(1)

    const serviceIds = [
      'emby',
      'tmdb',
      'webhook',
      'notifier',
      'telegram',
      'cloud115',
      'rapid',
      'cd2',
      'forward',
      'hdhive',
    ]
    for (const serviceId of serviceIds) {
      const service = page.locator(`.service-card[data-service="${serviceId}"]`)
      await expect(service).toBeInViewport()
      const box = await service.boundingBox()
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44)
      await service.click()
      await expect(page.locator(`article[data-panel="${serviceId}"]`)).toBeVisible()
      await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    }

    // 修改后的底部保存条必须留在视口内，且所有操作保持触摸可用。
    await page.locator('.service-card[data-service="emby"]').click()
    await page.locator('#settings_emby_base_url').fill('http://mobile-test:8096')
    const dock = page.locator('#dirtyDock')
    await expect(dock).toHaveClass(/is-visible/)
    await expect(dock).toBeInViewport()
    await expect(dock.getByRole('button', { name: '查看变更' })).toBeVisible()
    await expect(dock.getByRole('button', { name: '放弃' })).toBeVisible()
    await expect(dock.getByRole('button', { name: '保存', exact: true })).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await expect(dock).toBeInViewport()
  })
})

test.describe('mobile toast', () => {
  // 727：手机浏览器（Pixel 5 去掉地址栏）；851：装到桌面的全屏网页 / 更高的手机
  for (const height of [727, 851]) {
    test(`保存失败的提示还在时重新保存，浮动面板和弹窗底部的按钮照样点得到（高 ${height}）`, async ({
      page,
    }) => {
      // 保存失败会弹 5 秒的提示；马上再点「保存」→「应用全部」重试很常见。
      // 提示原来在右下角，× 能用鼠标点之后会压在这些按钮上，所以提示放在顶部居中
      await page.setViewportSize({ width: 393, height })
      await authAndMock(page)
      await page.route('**/admin/api/config/save', (route) =>
        route.fulfill({
          contentType: 'application/json',
          body: JSON.stringify({
            success: false,
            data: null,
            error: { code: 'HTTP_ERROR', message: 'emby unreachable' },
          }),
        }),
      )
      await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
      const baseUrl = page.locator('#settings_emby_base_url')
      await expect(baseUrl).toBeVisible({ timeout: 10_000 })
      await baseUrl.fill('http://test-emby:8096')
      await baseUrl.blur()
      const save = page.locator('#dirtyDock [data-action="save-config"]')
      await save.click()
      await page.locator('#btnDiffApply').click()

      const toast = page.locator('.toast', { hasText: '保存失败' })
      await waitForEnterTransition(toast)
      await expect(save).toBeEnabled()
      expect(
        await buttonsCoveredByToastClose(page, '#dirtyDock'),
        '× 不能压在浮动面板的按钮上',
      ).toEqual([])

      await save.click()
      // 进场类挂在遮罩上，弹窗本身跟着平移、缩放：等遮罩的类去掉
      await waitForEnterTransition(page.locator('.modal-overlay', { hasText: '未保存的变更' }))
      await expect(toast).toBeVisible()
      expect(
        await buttonsCoveredByToastClose(page, '.modal-footer'),
        '× 不能压在弹窗底部的按钮上',
      ).toEqual([])
    })
  }
})

// 媒体管理页头的当前模块 tab 被 tab 栏裁掉的像素（tab 栏窄屏下横向滚动，裁掉 = 看不到自己在哪页）。
async function currentTabClip(page: import('@playwright/test').Page): Promise<number> {
  return page.evaluate(() => {
    const nav = document.querySelector('.media-tabs-primary')
    const cur = nav?.querySelector('[aria-current="page"]')
    if (!nav || !cur) return Number.POSITIVE_INFINITY
    const n = nav.getBoundingClientRect()
    const c = cur.getBoundingClientRect()
    return Math.max(0, n.left - c.left, c.right - n.right)
  })
}

test.describe('media management header on phones', () => {
  // 页头右侧的操作按钮曾和 tab 挤一行：390 宽下「热榜订阅」整个被挤出 tab 栏，320 宽下四个页面的当前 tab 都被裁
  for (const size of [{ width: 390, height: 844 }, ULTRA_NARROW]) {
    test(`${size.width} 宽下当前模块 tab 完整露出`, async ({ page }) => {
      await authAndMock(page)
      await page.setViewportSize(size)
      for (const path of [
        '/admin/dedup',
        '/admin/dedup/monitor',
        '/admin/hotlist',
        '/admin/hotlist/builtins',
        '/admin/rapid',
      ]) {
        await page.goto(path, { waitUntil: 'domcontentloaded' })
        await expect(page.locator('.media-tabs-primary [aria-current="page"]')).toBeVisible({
          timeout: 10_000,
        })
        await expect
          .poll(() => currentTabClip(page), { timeout: 5_000, message: path })
          .toBeLessThanOrEqual(1)
      }
    })
  }
})

test.describe('task center on phones', () => {
  test('卡片一列排开，任务详情抽屉铺满屏幕，动作按钮能点', async ({ page }) => {
    await authAndMock(page)
    const mock = await mockNativeMedia(page, {
      jobs: [
        makeJob({
          job_id: 'job_a',
          task_name: '绝命毒师',
          state: 'failed',
          actions: { retry: true },
        }),
        makeJob({
          job_id: 'job_b',
          task_name: '黑镜',
          state: 'waiting_review',
          actions: { resume: true },
        }),
        makeJob({
          job_id: 'job_c',
          task_name: '三体',
          state: 'running',
          actions: { cancel: true },
        }),
      ],
    })
    await page.goto('/admin/tasks', { waitUntil: 'domcontentloaded' })
    const cards = page.locator('[data-section="attention"] [data-job]')
    await expect(cards).toHaveCount(2)
    const [a, b] = await Promise.all([cards.nth(0).boundingBox(), cards.nth(1).boundingBox()])
    expect(a && b && Math.abs(a.x - b.x)).toBeLessThanOrEqual(1)

    await page.locator('[data-job="job_c"] .tc-job-main').click()
    const drawer = page.locator('.drawer')
    await expect(drawer).toBeVisible()
    const box = await drawer.boundingBox()
    const width = page.viewportSize()?.width ?? 0
    expect(box && Math.round(box.width)).toBeGreaterThanOrEqual(width - 1)
    await drawer.locator('[data-job-action="cancel"]').click()
    await page.locator('.modal').getByRole('button', { name: '取消任务' }).click()
    await expect.poll(() => mock.writes.map((w) => w.path)).toEqual(['/jobs/job_c/cancel'])
  })
})

test.describe('config native cards on phones', () => {
  // 原生卡片（P2b）塞进原来的面板：320 超窄屏下不能把面板撑出横向滚动，HDHive 授权步骤也一样
  test('配置页的原生卡片在 320 超窄屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)
    await mockConfigNative(page, {
      re0Account: makeRe0Account({ state: 'disconnected', reason: null }),
    })
    await page.route('**/api/media/search/re0/authorize', (route) =>
      route.fulfill({
        status: 202,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: makeRe0Authorization() }),
      }),
    )
    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })
    for (const id of ['emby', 'cloud115', 'rapid', 'notifier', 'forward']) {
      await page.locator(`button.service-card[data-service="${id}"]`).click()
      await expect(page.locator(`article[data-panel="${id}"]`)).toBeVisible()
      await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    }
    await page.locator('button.service-card[data-service="hdhive"]').click()
    const oauth = page.locator('[data-role="re0-native"] .native-card').nth(1)
    await oauth.locator('[data-action="authorize"]').click()
    await expect(oauth.locator('[data-role="challenge"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await expect(oauth.locator('[data-action="confirm"]')).toBeVisible()
  })

  test('HDHive 的四种搜索方式在 320 下排成两行两列，选项名不折断', async ({ page }) => {
    await authAndMock(page)
    await mockConfigNative(page)
    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })
    await page.locator('button.service-card[data-service="hdhive"]').click()
    const group = page.locator('[data-field="native-re0-mode"]')
    await expect(group.locator('[role="radio"]')).toHaveCount(4)
    const layout = await group.evaluate((el) => {
      const radios = [...el.querySelectorAll<HTMLElement>('[role="radio"]')]
      const lines = (node: Element) => {
        const range = document.createRange()
        range.selectNodeContents(node)
        return range.getClientRects().length
      }
      return {
        tops: radios.map((b) => Math.round(b.getBoundingClientRect().top)),
        labelLines: radios.map((b) => lines(b.querySelector('.cfg-choice-label')!)),
      }
    })
    expect(layout.labelLines).toEqual([1, 1, 1, 1])
    expect(layout.tops[1]).toBe(layout.tops[0])
    expect(layout.tops[3]).toBe(layout.tops[2])
    expect(layout.tops[2]).toBeGreaterThan(layout.tops[0])
  })
})

test.describe('subscriptions on phones', () => {
  test('订阅设置和 TMDB 智能目录在 320 超窄屏与横屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)
    const media = await mockNativeMedia(page)
    media.config = {
      ...defaultConfig(),
      values: { ...defaultConfig().values, ...makeMediaConfig() },
    } as ConfigView
    media.smartDirs = {
      日韩剧: {
        media_types: ['tv'],
        path: '剧集/日韩/一个很长很长的目录名字用来看会不会撑破屏幕',
        priority: 1,
        conditions: { origin_country: 'JP,KR', title_keyword: '剧场版,特别篇,总集篇' },
      },
    }
    await mockSubscriptions(page)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/subscriptions/settings', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-section="cleanup"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/subscriptions/smart-dirs', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-rule="日韩剧"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await page.locator('[data-rule="日韩剧"] [data-action="edit"]').click()
    await expect(page.locator('[data-test="smart-dir-editor"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await expect(page.locator('[data-action="save-rule"]')).toBeInViewport()
  })

  test('订阅列表、详情和编辑在 320 超窄屏与横屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page)
    await mockSubscriptions(page, {
      subs: [makeSubscription(), makeMovieSubscription()],
      items: { sub_1: [makeItem(), makeItem({ episode: 2 })] },
    })

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/subscriptions', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-subscription]')).toHaveCount(2)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.locator('[data-subscription="sub_1"]').click()
    await expect(page.locator('h1.sh-title')).toHaveText('绝命毒师')
    await expect(page.locator('[data-cell="1-1"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await page.setViewportSize(ULTRA_NARROW)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.locator('[data-tab="edit"]').click()
    await expect(page.locator('[data-field="display_name"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
  })

  // 详情的五个 tab、搜索预览的候选筛选曾经在窄屏上挤到折字（「全/部」「待确/认」）：
  // 文字不折，放不下就在栏里横向滑，当前 tab 完整露出
  for (const size of [{ width: 390, height: 844 }, ULTRA_NARROW]) {
    test(`${size.width} 宽下详情 tab 和候选筛选不折字，当前 tab 完整露出`, async ({ page }) => {
      await authAndMock(page)
      await mockNativeMedia(page)
      await mockSubscriptions(page, { subs: [makeSubscription()], items: { sub_1: [makeItem()] } })
      await page.route('**/api/media/search-results/**', (route) => {
        const candidates = new URL(route.request().url()).pathname.endsWith('/candidates')
        const data = candidates
          ? { items: [makeCandidate()], next_cursor: null, total: null }
          : makeSearchSummary({ counts: { accepted: 1, rejected: 1, review: 1 } })
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data }),
        })
      })
      await page.setViewportSize(size)

      await page.goto('/admin/subscriptions/sub_1?tab=search&search=job_s', {
        waitUntil: 'domcontentloaded',
      })
      await expect(page.locator('[data-decision="unavailable"]')).toBeVisible()
      expect(await wrappedLabels(page, '.subs-tabs [role="tab"], [data-decision]')).toEqual([])
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1)
      // 常见的 390 宽手机上五个筛选一眼看全，不用滑
      if (size.width >= 390) {
        expect(
          await page.locator('.sp-filters').evaluate((el) => el.scrollWidth - el.clientWidth),
        ).toBeLessThanOrEqual(1)
      }

      await page.goto('/admin/subscriptions/sub_1?tab=edit', { waitUntil: 'domcontentloaded' })
      await expect(page.locator('[data-tab="edit"]')).toHaveAttribute('aria-selected', 'true')
      await expect
        .poll(() => clipWithin(page, '.subs-tabs', '[aria-selected="true"]'), { timeout: 5_000 })
        .toBeLessThanOrEqual(1)
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1)
    })
  }

  // 手机上季集每季一行横向滑：一行放不下时，还能滑的那边淡出一截，滑到头那边收掉
  test('390 宽下季集一行放不下时还能滑的那边淡出，滑到头收掉', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page)
    const season2 = Array.from({ length: 13 }, (_, i) => makeItem({ season: 2, episode: i + 1 }))
    await mockSubscriptions(page, {
      subs: [makeSubscription()],
      items: { sub_1: [makeItem(), ...season2] },
    })
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/admin/subscriptions/sub_1', { waitUntil: 'domcontentloaded' })
    const long = page.locator('[data-season-row="2"]')
    await expect(page.locator('[data-cell="2-13"]')).toBeAttached()
    await expect(long).toHaveClass(/fade-end/)
    await expect(long).not.toHaveClass(/fade-start/)
    await expect(page.locator('[data-season-row="1"]')).not.toHaveClass(/fade-(start|end)/)
    expect(
      await long.evaluate((el) => getComputedStyle(el).getPropertyValue('--em-fade-end').trim()),
    ).toBe('40px')

    await long.evaluate((el) => el.scrollTo({ left: el.scrollWidth }))
    await expect(long).toHaveClass(/fade-start/)
    await expect(long).not.toHaveClass(/fade-end/)
  })

  // 编辑页吸底的保存条曾经没有底（background 写成渐变套渐变，整条声明作废），「有没保存的修改」
  // 和按钮跟后面的表单叠在一起：要有玻璃底，贴在屏幕底部
  test('编辑页吸底的保存条有玻璃底，贴在屏幕底部', async ({ page }) => {
    await authAndMock(page)
    await mockNativeMedia(page)
    await mockSubscriptions(page, { subs: [makeSubscription()], items: { sub_1: [makeItem()] } })
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/admin/subscriptions/sub_1?tab=edit', { waitUntil: 'domcontentloaded' })
    await page.locator('[data-field="display_name"]').fill('绝命毒师（测试）')
    const bar = page.locator('.es-actions')
    await expect(bar).toContainText('有没保存的修改')
    const style = await bar.evaluate((el) => {
      const s = getComputedStyle(el)
      return {
        background: s.backgroundColor !== 'rgba(0, 0, 0, 0)' || s.backgroundImage !== 'none',
        blur: (s.backdropFilter || s.getPropertyValue('-webkit-backdrop-filter')).includes('blur'),
      }
    })
    expect(style).toEqual({ background: true, blur: true })
    const box = await bar.boundingBox()
    expect(box && box.y + box.height).toBeLessThanOrEqual(844)
    expect(box && box.y + box.height).toBeGreaterThan(844 - 40)
  })
})

/** 哪些按钮的文字折成了不止一行（按第一段文字的行框数） */
async function wrappedLabels(
  page: import('@playwright/test').Page,
  selector: string,
): Promise<string[]> {
  return page.evaluate((sel) => {
    const wrapped: string[] = []
    for (const el of document.querySelectorAll(sel)) {
      const text = [...el.childNodes].find(
        (n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? '').trim() !== '',
      )
      if (!text) continue
      const range = document.createRange()
      range.selectNodeContents(text)
      if (range.getClientRects().length > 1) wrapped.push((text.textContent ?? '').trim())
    }
    return wrapped
  }, selector)
}

/** 栏里某一项被栏边裁掉多少像素 */
async function clipWithin(
  page: import('@playwright/test').Page,
  navSelector: string,
  itemSelector: string,
): Promise<number> {
  return page.evaluate(
    ([navSel, itemSel]) => {
      const nav = document.querySelector(navSel)
      const cur = nav?.querySelector(itemSel)
      if (!nav || !cur) return Number.POSITIVE_INFINITY
      const n = nav.getBoundingClientRect()
      const c = cur.getBoundingClientRect()
      return Math.max(0, n.left - c.left, c.right - n.right)
    },
    [navSelector, itemSelector] as const,
  )
}

test.describe('STRM on phones', () => {
  test('任务列表、编辑抽屉、产物和设置在 320 超窄屏与横屏下不横向溢出', async ({ page }) => {
    await authAndMock(page)
    const media = await mockNativeMedia(page)
    await mockStrm(page, media, {
      tasks: [
        makeStrmTask({
          task_id: 't1',
          name: '115 电影和一个很长很长的任务名字用来看会不会撑破屏幕',
          path_mappings: [
            {
              mapping_id: 'm1',
              cloud_root_id: '2345',
              output_root: '/strm/movies/一个很长很长的输出目录名字用来看会不会撑破屏幕',
              enabled: true,
            },
          ],
        }),
      ],
      // 不属于任务的生成配置（订阅单独建的）：路径长、右边三个按钮
      loose: [
        makeStrmProfile({
          profile_id: 'p9',
          name: '订阅单独建的生成配置',
          mapping_set_id: null,
          output_root: '/private/tmp/strm/subscriptions/一个很长很长的输出目录名字',
        }),
      ],
      artifacts: [
        makeArtifact({
          artifact_id: 'a1',
          profile_id: 'p_t1_m1',
          relative_path: 'A Very Long Movie Title (2021)/A Very Long Movie Title (2021) 2160p.strm',
        }),
      ],
    })

    await page.setViewportSize(ULTRA_NARROW)
    await page.goto('/admin/strm', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-task="t1"]')).toBeVisible()
    await expect(page.locator('[data-profile="p9"] [data-action="archive"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    // 窄屏上「其他生成配置」的按钮放在内容下面，不挤在右边
    const looseMain = await page.locator('[data-profile="p9"] .st-loose-main').boundingBox()
    const looseActions = await page.locator('[data-profile="p9"] .st-map-actions').boundingBox()
    expect(looseActions!.y).toBeGreaterThanOrEqual(looseMain!.y + looseMain!.height - 1)
    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.setViewportSize(ULTRA_NARROW)
    await page.locator('[data-task="t1"] [data-action="edit"]').click()
    await expect(page.locator('[data-test="strm-task-editor"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await expect(page.locator('[data-action="save-task"]')).toBeInViewport()

    await page.goto('/admin/strm/artifacts', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-artifact="a1"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)

    await page.goto('/admin/strm/settings', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('[data-section="playback"]')).toBeVisible()
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
    await page.setViewportSize(LANDSCAPE)
    await expect.poll(() => horizontalOverflow(page), { timeout: 5_000 }).toBeLessThanOrEqual(1)
  })
})
