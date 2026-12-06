import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useConfigStore } from '@/features/config/store'
import ForwardPanel from '@/features/config/components/panels/ForwardPanel.vue'
import ServiceRail from '@/features/config/components/ServiceRail.vue'
import DiffModal from '@/features/config/components/DiffModal.vue'
import { unflattenPayload } from '@/features/config/fieldRegistry'

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []
const defaults = {
  forward_debug: false,
  forward_season_filter: false,
  forward_sub_cache_ttl: 600,
  forward_mediahelp_base: 'https://mediahelp.example.test',
  forward_mediahelp_username: 'sample-user',
  forward_mediahelp_password: '',
  forward_token: '',
  forward_allow_no_token: false,
  forward_allow_public_notify: false,
  forward_rex_session_ttl_days: 30,
  forward_rex_session_auto_renew: true,
}

function mountOptions() {
  const pinia = createPinia()
  return {
    pinia,
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  }
}

function configure(wrapper: VueWrapper, pinia: ReturnType<typeof createPinia>) {
  const store = useConfigStore(pinia)
  Object.assign(store.original, defaults)
  Object.assign(store.current, defaults)
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return store
}

async function mountPanel(values: Record<string, unknown> = {}) {
  const { pinia, global } = mountOptions()
  const wrapper = mount(ForwardPanel, { global })
  const store = configure(wrapper, pinia)
  Object.assign(store.original, values)
  Object.assign(store.current, values)
  await nextTick()
  return { wrapper, store }
}

beforeEach(() => {
  localStorage.clear()
  useToast().items.splice(0)
  fetchMock.mockReset()
  fetchMock.mockResolvedValue(
    new Response(JSON.stringify({ success: true, data: { ok: true } }), {
      headers: { 'Content-Type': 'application/json' },
    }),
  )
  // 面板会读原生媒体后端的能力表（原生订阅后端时换说明）：这里当后端没部署原生媒体（404），
  // 面板和原来一样；fetchMock 只看配置页自己的请求
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) =>
    String(input).startsWith('/api/media/')
      ? Promise.resolve(
          new Response(
            JSON.stringify({ success: false, error: { code: 'NOT_FOUND', message: 'Not Found' } }),
            { status: 404, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      : fetchMock(input, init),
  )
})

afterEach(() => {
  cleanup.splice(0).forEach((dispose) => dispose())
  window.history.replaceState({}, '', '/')
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Forward / Rex shared subscription panel', () => {
  it('shows each client entry at the current origin without inferring a proxy prefix', async () => {
    window.history.replaceState({}, '', '/nested/admin/config#forward')
    const { wrapper } = await mountPanel()

    expect(wrapper.get('h2').text()).toBe('Forward / Rex 订阅桥')
    expect(wrapper.attributes('data-panel')).toBe('forward')
    expect(wrapper.get('#forward-endpoint').text()).toBe(`${window.location.origin}/forward`)
    expect(wrapper.get('#rex-endpoint').text()).toBe(`${window.location.origin}/rex`)
    expect(wrapper.get('#rex-endpoint').text()).not.toContain('/nested/')
    expect(wrapper.text()).toContain('反向代理')
  })

  it('draws both clients and the upstream with their official app icons', async () => {
    const { wrapper } = await mountPanel()
    const brands = wrapper
      .findAll('.fwd-topo [data-brand]')
      .map((el) => el.attributes('data-brand'))

    expect(brands).toEqual(['forward', 'rex', 'mediahelp'])
  })

  it('explains the bound Rex account and session separately from Forward and callbacks', async () => {
    const { wrapper } = await mountPanel()
    const sections = wrapper.findAll('details')
    const rex = sections.find((section) => section.find('summary').text() === 'Rex 会话')

    expect(rex).toBeDefined()
    expect(rex!.text()).toContain('账号密码')
    expect(rex?.text()).toContain('MediaHelp 用户名')
    expect(rex?.text()).toContain('只绑定一个上游账号')
    expect(rex?.text()).toContain('自动签发 Bearer 会话')
    expect(rex?.text()).toContain('自动续期')
    expect(rex?.text()).toContain('剩余有效期不超过一半')
    expect(rex?.text()).toContain('已经过期的会话仍须重新登录')
    expect(rex?.text()).toContain('修改上游账号、地址或已保存密码后，请在 Rex 重新登录')
    expect(rex?.text()).toContain('不受 Forward 无 Token 或公开回调开关影响')
    expect(rex?.get('#forward_rex_session_ttl_days').attributes('min')).toBe('1')
    expect(rex?.get('#forward_rex_session_ttl_days').attributes('max')).toBe('365')
    expect(sections.some((section) => section.find('summary').text() === 'Forward 鉴权')).toBe(true)
    expect(
      sections.some((section) => section.find('summary').text() === 'MediaHelp 通知回调'),
    ).toBe(true)
  })

  it('saves Rex lifetime and renewal through the existing forward group', async () => {
    const { wrapper, store } = await mountPanel()
    const rex = wrapper
      .findAll('details')
      .find((section) => section.find('summary').text() === 'Rex 会话')!
    await rex.get('#forward_rex_session_ttl_days').setValue('7')
    const toggle = rex.get('[role="switch"]')
    expect(toggle.attributes('aria-checked')).toBe('true')
    await toggle.trigger('click')
    expect(store.current.forward_rex_session_auto_renew).toBe(false)
    expect(
      unflattenPayload({
        forward_rex_session_ttl_days: store.current.forward_rex_session_ttl_days,
        forward_rex_session_auto_renew: store.current.forward_rex_session_auto_renew,
      }),
    ).toEqual({ forward: { rex_session_ttl_days: 7, rex_session_auto_renew: false } })
    expect(store.dirtyByServiceMap.get('forward')).toBe(2)
  })

  it('keeps shared season and cache keys while explaining the whole-series default', async () => {
    const { wrapper, store } = await mountPanel()
    const toggle = wrapper
      .findAll('[role="switch"]')
      .find((button) => button.text().includes('启用季度过滤'))!

    expect(toggle.text()).toContain('关闭时按整部剧订阅')
    await toggle.trigger('click')
    expect(store.current.forward_season_filter).toBe(true)
    expect(toggle.attributes('aria-checked')).toBe('true')
    expect(wrapper.get('#forward_sub_cache_ttl').attributes('type')).toBe('number')
    expect(Object.keys(store.current).some((key) => key.startsWith('rex_'))).toBe(false)
  })

  it.each(['saved****token', 'new-forward-token'])(
    'does not claim anonymous Forward access when a token is configured (%s)',
    async (token) => {
      const { wrapper } = await mountPanel({ forward_token: token, forward_allow_no_token: true })

      expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('鉴权已放开')
      expect(wrapper.text()).toContain('仅在未配置 Forward Token 时生效')
      expect(wrapper.text()).toContain('已配置时仍须提供 X-Forward-Token')
    },
  )

  it('keeps a saved Forward token configured when its edit field is cleared to leave it unchanged', async () => {
    const { wrapper } = await mountPanel({
      forward_token: 'saved****token',
      forward_allow_no_token: true,
    })
    await wrapper.get('#forward_token').setValue('')

    expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
  })

  it('says Forward rejects every request when neither a token nor anonymous access is set', async () => {
    // 后端默认拒绝：没配 Token、也没打开「允许无 Token」时，/forward 一律 401。
    const { wrapper } = await mountPanel()
    const auth = wrapper
      .findAll('details')
      .find((section) => section.find('summary').text() === 'Forward 鉴权')!

    expect(wrapper.get('.fwd-client small').text()).toBe('未设置 Token，拒绝访问')
    expect(auth.text()).toContain('还没有设置 Forward Token：/forward 的请求都会返回 401')
    expect(auth.text()).toContain('默认关闭')
    expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
  })

  it('drops the rejection note once a Forward token is saved', async () => {
    const { wrapper } = await mountPanel({ forward_token: 'saved****token' })

    expect(wrapper.get('.fwd-client small').text()).toBe('需 X-Forward-Token')
    expect(wrapper.text()).not.toContain('/forward 的请求都会返回 401')
  })

  it('limits the no-token warning to Forward when the token is absent', async () => {
    const { wrapper } = await mountPanel({ forward_allow_no_token: true })

    expect(wrapper.get('.fwd-warn-pill').text()).toBe('Forward 允许无 Token')
    expect(wrapper.text()).not.toContain('当前 Bridge 可被未鉴权请求调用')
    expect(wrapper.text()).toContain('Rex 仍须使用登录会话')
  })

  it('describes public callbacks conditionally without claiming either client has relaxed auth', async () => {
    const { wrapper } = await mountPanel({
      forward_token: 'saved****token',
      forward_allow_public_notify: true,
    })

    expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
    const callback = wrapper
      .findAll('details')
      .find((section) => section.find('summary').text() === 'MediaHelp 通知回调')!
    expect(callback.text()).toContain('/notify/mediahelp')
    expect(callback.text()).toContain('仅在未配置 MediaHelp Token 时生效')
    expect(callback.text()).toContain('已配置时仍须校验 Token')
    expect(callback.text()).toContain('不控制 Forward / Rex 客户端鉴权')
    expect(callback.findAll('[role="switch"]')).toHaveLength(1)
  })

  it('tests only MediaHelp through the existing API and labels success as upstream connectivity', async () => {
    const { wrapper, store } = await mountPanel()
    await wrapper.get('#forward_mediahelp_password').setValue('test-only-password')
    const button = wrapper
      .findAll('button')
      .find((candidate) => candidate.text().includes('测试 MediaHelp'))!
    await button.trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/admin/api/config/test/mediahelp')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      base: defaults.forward_mediahelp_base,
      username: defaults.forward_mediahelp_username,
      password: 'test-only-password',
    })
    expect(store.services.forward.status).toBe('ok')
    expect(wrapper.get('.svc-panel-actions .status-pill').text()).toContain('MediaHelp')
    expect(wrapper.get('.fwd-test-result').text()).toContain('MediaHelp 连接正常')
    expect(toasts()).toEqual([{ type: 'success', message: 'MediaHelp 连接成功' }])
    expect(wrapper.text()).toContain('缺少上游 Token 时会先登录')
    expect(wrapper.text()).toContain('不验证 Rex 登录会话或 Telegram 消息送达')
  })

  it('renders the forward_enabled master switch in the header so it can be turned back on', async () => {
    const { wrapper, store } = await mountPanel({ forward_enabled: true })
    const master = wrapper.get('.svc-panel-head [role="switch"]')

    expect(master.attributes('aria-checked')).toBe('true')
    await master.trigger('click')
    expect(store.current.forward_enabled).toBe(false)
    expect(store.dirtyByServiceMap.get('forward')).toBe(1)
    expect(wrapper.text()).toContain('/forward/ping')
  })

  it('describes debug mode as exposing the sub-cache endpoint, not as extra logging', async () => {
    const { wrapper } = await mountPanel()
    const toggle = wrapper
      .findAll('[role="switch"]')
      .find((button) => button.text().includes('调试模式'))!

    expect(toggle.text()).toContain('/forward/debug/sub-cache')
    expect(toggle.text()).not.toContain('记录共享订阅流程的详细日志')
  })

  it('updates rail and change-preview names while preserving the forward group and secret masking', async () => {
    const { pinia, global } = mountOptions()
    const Fixture = defineComponent({
      setup: () => () => h('div', [h(ServiceRail), h(DiffModal, { open: true })]),
    })
    const wrapper = mount(Fixture, { global })
    const store = configure(wrapper, pinia)
    store.setField('forward_token', 'test-only-unrendered-secret')
    await nextTick()

    const tab = wrapper.get('[data-service="forward"]')
    expect(tab.text()).toContain('Forward / Rex 订阅桥')
    await tab.trigger('click')
    expect(store.activeService).toBe('forward')
    expect(wrapper.get('.diff-group-head').text()).toBe('Forward / Rex 订阅桥')
    expect(wrapper.text()).not.toContain('test-only-unrendered-secret')
    expect(wrapper.get('.diff-key').text()).toBe('token')
  })
})

// 后端 services/mediahelp/usecases.py 每种没成都回固定 code 和一句中文；响应信封把 code 放在 error.details.payload.code。
function mediahelpFailure(code: string, detail: string): Response {
  const error = {
    code: 'HTTP_ERROR',
    message: detail,
    details: { http_status: 200, payload: { code } },
  }
  return new Response(JSON.stringify({ success: false, data: null, error }), {
    headers: { 'Content-Type': 'application/json' },
  })
}

async function runMediahelpTest(wrapper: VueWrapper): Promise<void> {
  const button = wrapper
    .findAll('button')
    .find((candidate) => candidate.text().includes('测试 MediaHelp'))!
  await button.trigger('click')
  await flushPromises()
}

function toasts() {
  return useToast().items.map(({ type, message }) => ({ type, message }))
}

// 离开配置页时 main.ts 的路由守卫会 abortInflight：请求一直挂着，直到被取消。
function pendingUntilAborted(_input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  return new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
  })
}

async function mountWithClient() {
  const { pinia, global } = mountOptions()
  const client = global.provide[API_KEY as symbol] as ApiClient
  const wrapper = mount(ForwardPanel, { global })
  const store = configure(wrapper, pinia)
  await nextTick()
  return { wrapper, store, client }
}

const STATUS_KEY = 'subnotifyhub:config-service-status:v1'

function savedForwardState(): unknown {
  return JSON.parse(localStorage.getItem(STATUS_KEY) ?? '{}').forward
}

describe('MediaHelp test result', () => {
  it.each([
    [
      'MEDIAHELP_LOGIN_FAILED',
      'MediaHelp 拒绝了这组账号密码（HTTP 401）。建议：核对用户名和密码。',
      'err',
      'MediaHelp 登录失败',
      '登录失败',
    ],
    [
      'MEDIAHELP_TOKEN_REJECTED',
      'MediaHelp 不认已保存的 Token（HTTP 403）。建议：Token 可能已失效。',
      'err',
      'MediaHelp Token 失效',
      'Token 失效',
    ],
    [
      'MEDIAHELP_UNREACHABLE',
      'MediaHelp 连不上（ConnectError），这次不算登录失败。建议：检查地址。',
      'err',
      'MediaHelp 连不上',
      '连不上',
    ],
    [
      'MEDIAHELP_TOKEN_STORE_FAILED',
      'MediaHelp 接受了登录，但本地写 token 失败（OSError）。',
      'err',
      '本地写 Token 失败',
      '本地写 Token 失败',
    ],
    [
      'MEDIAHELP_UNEXPECTED_RESPONSE',
      'MediaHelp 的订阅列表接口回了意料之外的结果（HTTP 404）。',
      'err',
      'MediaHelp 响应不对',
      '响应不对',
    ],
    [
      'MEDIAHELP_UNEXPECTED_ERROR',
      'MediaHelp 连通性测试时出了意外错误（RuntimeError: boom）。',
      'err',
      'MediaHelp 测试出错',
      '测试出错',
    ],
    [
      'MEDIAHELP_RATE_LIMITED',
      'MediaHelp 在限流（HTTP 429），这次不算登录失败。建议：等 30 秒后再试。',
      'warn',
      'MediaHelp 在限流',
      '在限流',
    ],
    [
      'MEDIAHELP_NOT_CONFIGURED',
      '没填 MediaHelp 地址（MEDIAHELP_BASE）。建议：在「上游 MediaHelp」里填好地址再测试。',
      'warn',
      'MediaHelp 未配置',
      '未配置',
    ],
  ])(
    'shows %s by its own reason instead of a generic connection failure',
    async (code, detail, status, pill, node) => {
      fetchMock.mockResolvedValue(mediahelpFailure(code, detail))
      const { wrapper, store } = await mountPanel()
      await runMediahelpTest(wrapper)

      expect(store.services.forward.status).toBe(status)
      expect(store.services.forward.facts).toEqual({ code })
      expect(wrapper.get('[data-status-pill="forward"]').text()).toBe(pill)
      expect(wrapper.get('.fwd-up small').text()).toBe(node)
      expect(wrapper.get('.fwd-up').attributes('data-tone')).toBe(status)
      const result = wrapper.get('.fwd-test-result')
      expect(result.attributes('data-tone')).toBe(status)
      // 后端那句话已经说清原因和建议：原样显示，不再套「连接失败：」
      expect(result.text()).toBe(detail)
      expect(wrapper.text()).not.toContain('连接失败')
      expect(toasts()).toEqual([{ type: status === 'warn' ? 'warn' : 'error', message: detail }])
      expect(savedForwardState()).toMatchObject({ status, message: detail, facts: { code } })
    },
  )
  it('reads the code from an old-style answer that was not wrapped in an envelope', async () => {
    const detail = 'MediaHelp 拒绝了这组账号密码（HTTP 401）。建议：核对用户名和密码。'
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ ok: false, code: 'MEDIAHELP_LOGIN_FAILED', detail }), {
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const { wrapper, store } = await mountPanel()
    await runMediahelpTest(wrapper)

    expect(store.services.forward.facts).toEqual({ code: 'MEDIAHELP_LOGIN_FAILED' })
    expect(wrapper.get('[data-status-pill="forward"]').text()).toBe('MediaHelp 登录失败')
    expect(wrapper.get('.fwd-test-result').text()).toBe(detail)
  })

  it('says the test did not finish when the failure has no MediaHelp code', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
    const { wrapper, store } = await mountPanel()
    await runMediahelpTest(wrapper)

    expect(store.services.forward.status).toBe('err')
    expect(store.services.forward.facts).toBeUndefined()
    expect(wrapper.get('[data-status-pill="forward"]').text()).toBe('MediaHelp 测试失败')
    expect(wrapper.get('.fwd-test-result').text()).toBe('MediaHelp 测试没完成：网络异常')
    expect(toasts()).toEqual([{ type: 'error', message: 'MediaHelp 测试没完成：网络异常' }])
  })

  it('shows the sentence of a MediaHelp code this page does not know yet', async () => {
    const detail = 'MediaHelp 回了一个新的原因。建议：按日志排查。'
    fetchMock.mockResolvedValue(mediahelpFailure('MEDIAHELP_SOMETHING_NEW', detail))
    const { wrapper } = await mountPanel()
    await runMediahelpTest(wrapper)

    expect(wrapper.get('[data-status-pill="forward"]').text()).toBe('MediaHelp 测试失败')
    expect(wrapper.get('.fwd-test-result').text()).toBe(detail)
  })

  it('keeps a warning toast on screen as long as a failure toast, since both carry a full sentence', async () => {
    fetchMock.mockResolvedValue(
      mediahelpFailure('MEDIAHELP_RATE_LIMITED', 'MediaHelp 在限流（HTTP 429）。'),
    )
    const { wrapper } = await mountPanel()
    await runMediahelpTest(wrapper)

    expect(useToast().items[0].duration).toBe(5000)
  })

  it('restores the saved reason after a reload', async () => {
    const detail =
      '没填 MediaHelp 地址（MEDIAHELP_BASE）。建议：在「上游 MediaHelp」里填好地址再测试。'
    localStorage.setItem(
      STATUS_KEY,
      JSON.stringify({
        forward: {
          status: 'warn',
          message: detail,
          ts: 1,
          source: 'manual',
          facts: { code: 'MEDIAHELP_NOT_CONFIGURED' },
        },
      }),
    )
    const { wrapper } = await mountPanel()

    expect(wrapper.get('[data-status-pill="forward"]').text()).toBe('MediaHelp 未配置')
    expect(wrapper.get('.fwd-test-result').attributes('data-tone')).toBe('warn')
    expect(wrapper.get('.fwd-test-result').text()).toBe(detail)
  })

  it.each([
    ['err', 'MediaHelp 测试失败'],
    ['warn', 'MediaHelp 需要注意'],
  ])('still reads a %s saved before results carried a code', async (status, pill) => {
    localStorage.setItem(
      STATUS_KEY,
      JSON.stringify({ forward: { status, message: 'http_401', ts: 1, source: 'manual' } }),
    )
    const { wrapper } = await mountPanel()

    expect(wrapper.get('[data-status-pill="forward"]').text()).toBe(pill)
    expect(wrapper.get('.fwd-test-result').text()).toBe('MediaHelp 测试没完成：http_401')
  })

  it('puts the earlier result back when leaving the page cancels the test', async () => {
    const earlier = {
      status: 'err',
      message: 'MediaHelp 连不上（ConnectError）。',
      ts: 1,
      source: 'manual',
      facts: { code: 'MEDIAHELP_UNREACHABLE' },
    }
    localStorage.setItem(STATUS_KEY, JSON.stringify({ forward: earlier }))
    fetchMock.mockImplementation(pendingUntilAborted)
    const { wrapper, store, client } = await mountWithClient()

    await runMediahelpTest(wrapper)
    expect(store.services.forward.status).toBe('loading')
    expect(wrapper.get('[data-status-pill="forward"]').text()).toBe('MediaHelp 检测中…')
    client.abortInflight('route-change')
    await flushPromises()

    // 取消不是 MediaHelp 的结论：不记成失败、不弹提示，刷新后看到的还是上一次的结果
    expect(store.services.forward).toEqual(earlier)
    expect(toasts()).toEqual([])
    expect(savedForwardState()).toEqual(earlier)
  })

  it('leaves a field edit alone when the cancelled test comes back afterwards', async () => {
    fetchMock.mockImplementation(pendingUntilAborted)
    const { wrapper, store, client } = await mountWithClient()

    await runMediahelpTest(wrapper)
    store.setField('forward_mediahelp_base', 'https://other.example.test')
    client.abortInflight('route-change')
    await flushPromises()

    expect(store.services.forward).toMatchObject({ status: 'idle', source: 'edit' })
    expect(toasts()).toEqual([])
  })
})
