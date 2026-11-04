import { test, expect } from '@playwright/test'
import { authAndMock, buttonsCoveredByToastClose, waitForEnterTransition } from './helpers'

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
    await page.route('**/api/netdisk-rapid/tasks**', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            items: Array.from({ length: 40 }, (_, i) => ({
              task_id: `task-${i}`,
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
            })),
            next_cursor: null,
          },
        }),
      })
    })

    await page.goto('/admin/rapid', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.rapid-task-list-virtual')).toBeVisible({ timeout: 10_000 })
    const renderedCards = await page.locator('.rapid-task-card').count()
    expect(renderedCards).toBeGreaterThan(0)
    expect(renderedCards).toBeLessThan(40)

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
