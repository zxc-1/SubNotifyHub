import { test, expect } from '@playwright/test'
import { authAndMock } from './helpers'

test.describe('admin_config 业务流程', () => {
  test('Rex 有效期与续期开关保存到共享 forward 分组', async ({ page }) => {
    await authAndMock(page)
    await page.route('**/admin/api/config/get', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { config: { forward: { rex_session_ttl_days: 30, rex_session_auto_renew: true } } },
        }),
      }),
    )
    let savedPayload: unknown = null
    await page.route('**/admin/api/config/save', (route) => {
      savedPayload = route.request().postDataJSON()
      return route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: { ok: true } }),
      })
    })
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await page.getByRole('tab', { name: /Forward \/ Rex 订阅桥/ }).click()
    const panel = page.locator('[data-panel="forward"]')
    await expect(panel.getByRole('heading', { name: 'Forward / Rex 订阅桥' })).toBeVisible()
    await panel
      .locator('summary')
      .filter({ hasText: /^Rex 会话$/ })
      .click()
    const lifetime = panel.locator('#forward_rex_session_ttl_days')
    await expect(lifetime).toHaveValue('30')
    await lifetime.fill('7')
    const renewal = panel.getByRole('switch', { name: /自动续期/ })
    await expect(renewal).toHaveAttribute('aria-checked', 'true')
    await renewal.click()
    await expect(renewal).toHaveAttribute('aria-checked', 'false')
    await page.locator('#dirtyDock [data-action="save-config"]').click()
    await expect(page.locator('.diff-row')).toHaveCount(2)
    await page.locator('#btnDiffApply').click()
    await expect
      .poll(() => savedPayload)
      .toEqual({
        forward: { rex_session_ttl_days: 7, rex_session_auto_renew: false },
      })
    await expect(page.getByText(/已保存\s*2\s*处变更/)).toBeVisible()
  })

  test('滚到底时左侧服务列表不会被顶到顶栏下面', async ({ page }) => {
    // 列表 sticky 在顶栏下方；它的最大高度没扣掉页面底部留白时，滚到底会被往上顶，工具条钻到顶栏下
    await page.setViewportSize({ width: 1280, height: 600 })
    await authAndMock(page)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    const rail = page.locator('.service-rail')
    await expect(rail).toBeVisible({ timeout: 10_000 })
    await page.locator('button.service-card[data-service="notifier"]').click()
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0)
    const topbar = await page.locator('.topbar').boundingBox()
    const box = await rail.boundingBox()
    expect(box!.y).toBeGreaterThanOrEqual(topbar!.y + topbar!.height)
    expect(box!.y + box!.height).toBeLessThanOrEqual(600)
  })

  test('左侧服务列表渲染 10 个服务，顶部工具条提供重载/导入/导出', async ({ page }) => {
    await authAndMock(page)
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({ timeout: 10_000 })

    await expect(page.locator('.service-card')).toHaveCount(10)
    const toolbar = page.locator('.rail-toolbar')
    await expect(toolbar.getByRole('button', { name: '重新加载配置' })).toBeVisible()
    await expect(toolbar.getByRole('button', { name: '导入配置' })).toBeVisible()
    await expect(toolbar.getByRole('button', { name: '导出配置' })).toBeVisible()
  })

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
    await expect(page.locator('.service-rail')).toBeVisible({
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
    await expect(page.locator('.service-rail')).toBeVisible({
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
    await expect(page.locator('.service-rail')).toBeVisible({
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

    // 成功 toast 显示 server_name，左侧状态点和面板状态切到已连接。
    await expect(page.getByText(/Emby 连接成功.*TestEmby/)).toBeVisible({ timeout: 5_000 })
    await expect(page.locator('.service-card[data-service="emby"]')).toHaveAttribute(
      'data-status',
      'ok',
    )
    await expect(page.locator('[data-status-pill="emby"]')).toContainText('已连接')

    await page.reload({ waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.locator('.service-card[data-service="emby"]')).toHaveAttribute(
      'data-status',
      'ok',
    )
    await expect(page.locator('[data-status-pill="emby"]')).toContainText('已连接')
  })

  test('Emby 测试连接：已保存的敏感 API Key 用后端配置兜底，不把 phantom 当真实 key', async ({
    page,
  }) => {
    await authAndMock(page)

    await page.route('**/admin/api/config/get', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            config: {
              settings: {
                emby_base_url: 'http://saved-emby:8096',
                emby_api_key: '***',
                tmdb_api_key: '',
              },
              telegram: {},
              cloud115: {},
              hdhive: {},
              forward: {},
              notifier: {},
            },
          },
        }),
      })
    })

    let testPayload: unknown = null
    await page.route('**/admin/api/config/test/emby', async (route) => {
      if (route.request().method() === 'POST') {
        testPayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            data: { server: { server_name: 'SavedEmby' } },
          }),
        })
      }
      return route.fallback()
    })

    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await page.getByRole('button', { name: '测试连接' }).click()

    await expect
      .poll(() => testPayload, { timeout: 5_000 })
      .toMatchObject({
        url: 'http://saved-emby:8096',
        key: '',
      })
    await expect(page.getByText(/Emby 连接成功.*SavedEmby/)).toBeVisible({ timeout: 5_000 })
  })

  test('Forward 测试 MediaHelp：使用表单中的地址用户名密码触发 token 获取与探活', async ({
    page,
  }) => {
    await authAndMock(page)

    await page.route('**/admin/api/config/get', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            config: {
              settings: { emby_base_url: '', emby_api_key: '', tmdb_api_key: '' },
              telegram: {},
              cloud115: {},
              hdhive: {},
              forward: {
                mediahelp_base: 'https://mediahelp.example',
                mediahelp_username: 'alice',
                mediahelp_password: '',
              },
              notifier: {},
            },
          },
        }),
      })
    })

    let mediahelpPayload: unknown = null
    await page.route('**/admin/api/config/test/mediahelp', async (route) => {
      if (route.request().method() === 'POST') {
        mediahelpPayload = JSON.parse(route.request().postData() ?? '{}')
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true, data: { ok: true } }),
        })
      }
      return route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ ok: false, detail: 'expected POST with form credentials' }),
      })
    })

    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await expect(page.locator('.service-rail')).toBeVisible({
      timeout: 10_000,
    })

    await page.locator('.service-card[data-service="forward"]').click()
    await page
      .locator('article[data-panel="forward"] summary')
      .filter({ hasText: /^上游 MediaHelp$/ })
      .click()
    await page.locator('#forward_mediahelp_password').fill('secret')
    await page.getByRole('button', { name: '测试 MediaHelp' }).click()

    await expect
      .poll(() => mediahelpPayload, { timeout: 5_000 })
      .toMatchObject({
        base: 'https://mediahelp.example',
        username: 'alice',
        password: 'secret',
      })
    await expect(page.getByText('MediaHelp 连接成功')).toBeVisible({ timeout: 5_000 })
  })

  test('后端拒绝某个字段：提示换成页面上的叫法，切到那个面板并聚焦该字段', async ({ page }) => {
    await authAndMock(page)
    await page.route('**/admin/api/config/get', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: {
            config: { hdhive: { checkin_schedule_mode: 'cron', checkin_cron: '5 9 * * *' } },
          },
        }),
      }),
    )
    // save_unified_config 回 {ok:false, detail}，信封中间件转成 HTTP 200 + success:false
    await page.route('**/admin/api/config/save', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          success: false,
          data: null,
          error: { code: 'HTTP_ERROR', message: 'invalid config value: hdhive.checkin_cron' },
        }),
      }),
    )
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await page.locator('.service-card[data-service="hdhive"]').click()
    const cron = page.locator('#hdhive_checkin_cron')
    await expect(cron).toHaveValue('5 9 * * *')
    // 段数对、取值越界：前端只查段数，要靠后端拒绝
    await cron.fill('99 9 * * *')
    await page.locator('.service-card[data-service="emby"]').click()

    await page.locator('#dirtyDock [data-action="save-config"]').click()
    await page.locator('#btnDiffApply').click()

    await expect(page.getByText('保存失败：「HDHive」里的「Cron 表达式」值无效')).toBeVisible()
    await expect(page.locator('.service-card[data-service="hdhive"]')).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await expect(page.locator('#hdhive_checkin_cron')).toBeFocused()
  })

  test('改过的字段还有错时不能保存；点提示切回去、展开折叠的分区并聚焦该字段', async ({ page }) => {
    await authAndMock(page)
    await page.route('**/admin/api/config/get', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          data: { config: { forward: { rex_session_ttl_days: 30 } } },
        }),
      }),
    )
    let saveCalls = 0
    await page.route('**/admin/api/config/save', (route) => {
      saveCalls += 1
      return route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({ success: true, data: {} }),
      })
    })
    await page.goto('/admin/config', { waitUntil: 'domcontentloaded' })
    await page.locator('.service-card[data-service="forward"]').click()
    await page
      .locator('article[data-panel="forward"] summary')
      .filter({ hasText: /^Rex 会话$/ })
      .click()
    const lifetime = page.locator('#forward_rex_session_ttl_days')
    await expect(lifetime).toHaveValue('30')
    await lifetime.fill('400')
    await page.locator('.service-card[data-service="emby"]').click()

    await expect(
      page.locator('#dirtyDock').getByRole('button', { name: '保存', exact: true }),
    ).toBeDisabled()
    const issue = page.locator('[data-action="reveal-field-issue"]')
    await expect(issue).toContainText(
      '「Forward / Rex 订阅桥」里的「Rex 会话有效期」：不能大于 365，保存会失败',
    )

    await issue.click()

    await expect(page.locator('#forward_rex_session_ttl_days')).toBeFocused()
    expect(saveCalls).toBe(0)
  })
})
