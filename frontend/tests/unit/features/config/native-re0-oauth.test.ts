// HDHive 面板的「官方接口授权」卡片：应用 ID / 回调地址（PATCH /config 的 search.re0）、
// 应用密钥（POST /search/credentials/re0 和 /revoke）、账号授权（/search/re0/authorize、confirm、disconnect）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { PENDING_STORAGE_KEY } from '@/api/media/request'
import { API_KEY } from '@/composables/useApi'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import NativeRe0OAuthCard from '@/features/config/components/native/NativeRe0OAuthCard.vue'
import { useNativeConfig } from '@/features/config/components/native/nativeConfig'
import {
  accountLine,
  canAuthorize,
  canDisconnect,
  parseCallback,
  re0AppSection,
} from '@/features/config/components/native/re0OAuthView'
import type { ConfigView, MediaConfig, Re0Account } from '@/types/media'
import { makeRe0Account, makeRe0Authorization } from '../../../fixtures/media/integrations'
import { makeConfigView } from '../../../fixtures/media/settings'
import { fail, ok, routeFetch, writes, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const CONFIG = '/api/media/config'
const ACCOUNT = '/api/media/search/re0/account'
const AUTHORIZE = '/api/media/search/re0/authorize'
const CONFIRM = '/api/media/search/re0/confirm'
const DISCONNECT = '/api/media/search/re0/disconnect'
const CREDENTIAL = '/api/media/search/credentials/re0'
const REVOKE = '/api/media/search/credentials/re0/revoke'
// 假密钥带 g–z 的字母，不会被随机生成的十六进制 ID 偶然包含
const SECRET = 'fixture-app-secret-qwz'
const AUTH_URL = makeRe0Authorization().authorization_url

const RE0 = {
  access_mode: 'api',
  base_url: 'https://re0.me',
  bot_username: null,
  client_id: null,
  credential_ref: null,
  protocol: 'hdhive_openapi_oauth',
  redirect_uri: null,
  unlock: { enabled: false, max_points_per_run: 0, max_unlocks_per_run: 0 },
}

function view(revision: number, re0: Record<string, unknown> = {}, secret = false): ConfigView {
  const base = makeConfigView(revision)
  return {
    ...base,
    secret_status: { re0: secret, dian115: false, tg_private: false },
    values: {
      ...base.values,
      search: { ...base.values.search, re0: { ...RE0, ...re0 } },
    } as MediaConfig,
  }
}

const APP = { client_id: 'snh-app', redirect_uri: 'https://example.test/callback' }
const READY = makeRe0Account({
  state: 'ready',
  account_revision: 4,
  account_generation: 1,
  masked_identity: '••••142',
  scopes: ['query', 'unlock'],
  expires_at: '2026-12-06T11:00:00Z',
  reason: null,
})

function setup(config: ConfigView, account: Re0Account, routes: Record<string, Handler> = {}) {
  const calls = routeFetch(fetchMock, {
    [`GET ${CONFIG}`]: () => ok(config),
    [`GET ${ACCOUNT}`]: () => ok(account),
    ...routes,
  })
  const w = mount(NativeRe0OAuthCard, {
    global: { plugins: [createPinia()], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  return { w, calls }
}

const reads = (calls: { method: string; path: string }[], path: string) =>
  calls.filter((c) => c.method === 'GET' && c.path === path).length
const toasts = () => useToast().items.map((t) => t.message)

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => {
  useToast().items.splice(0)
  useConfirm().answer(false)
  vi.unstubAllGlobals()
})

describe('re0AppSection', () => {
  it('草稿：应用 ID 和回调地址，没填是空', () => {
    expect(re0AppSection.read(makeConfigView(1).values)).toEqual({ client: '', redirect: '' })
    expect(re0AppSection.read(view(1, APP).values)).toEqual({
      client: 'snh-app',
      redirect: 'https://example.test/callback',
    })
  })

  it('只交改过的；去掉空格，清空交 null', () => {
    const base = re0AppSection.read(view(1, APP).values)
    expect(re0AppSection.patch(base, { ...base })).toBeNull()
    expect(re0AppSection.patch(base, { ...base, client: '  other-app ' })).toEqual({
      search: { re0: { client_id: 'other-app' } },
    })
    expect(re0AppSection.patch(base, { client: ' ', redirect: '' })).toEqual({
      search: { re0: { client_id: null, redirect_uri: null } },
    })
    expect(
      re0AppSection.patch(base, { ...base, redirect: ' https://example.test/callback ' }),
    ).toBeNull()
  })

  it('回调地址要是 http(s) 的完整地址，不带 ?、# 和账号密码；空着不报错', () => {
    const v = (redirect: string) => re0AppSection.validate!({ client: '', redirect }).redirect
    const message = '填 http:// 或 https:// 开头的完整地址，不能带 ? 和 #'
    expect(v('')).toBeUndefined()
    expect(v('https://example.test/callback')).toBeUndefined()
    expect(v(' http://192.168.1.2:8000/oauth ')).toBeUndefined()
    expect(v('example.test/callback')).toBe(message)
    expect(v('ftp://example.test/callback')).toBe(message)
    expect(v('https://example.test/callback?x=1')).toBe(message)
    expect(v('https://example.test/callback?')).toBe(message)
    expect(v('https://example.test/#cb')).toBe(message)
    expect(v('https://user:pw@example.test/cb')).toBe(message)
    expect(v('https://user@example.test/cb')).toBe(message)
    expect(v('https://:pw@example.test/cb')).toBe(message)
    expect(v('https://example.test:99999/cb')).toBe(message)
  })
})

describe('parseCallback', () => {
  it('完整地址：取 code 和 state，state 要和这次授权页里的一样', () => {
    expect(
      parseCallback(' https://example.test/callback?code=c-1&state=st-123 ', AUTH_URL),
    ).toEqual({ ok: true, code: 'c-1', state: 'st-123' })
    const other = parseCallback('https://example.test/callback?code=c-1&state=st-999', AUTH_URL)
    expect(other).toEqual({
      ok: false,
      error: '这个地址不是这一次授权的（state 对不上），请用刚打开的授权页重新同意',
    })
  })

  it('只有查询串或只有授权码：state 用授权页里的', () => {
    expect(parseCallback('?code=c%2F2&state=st-123', AUTH_URL)).toEqual({
      ok: true,
      code: 'c/2',
      state: 'st-123',
    })
    expect(parseCallback('code=c-3', AUTH_URL)).toEqual({ ok: true, code: 'c-3', state: 'st-123' })
    // 复制时漏了 https:// 也认
    expect(parseCallback('example.test/callback?code=c-5&state=st-123', AUTH_URL)).toEqual({
      ok: true,
      code: 'c-5',
      state: 'st-123',
    })
    expect(parseCallback('raw-code-4', AUTH_URL)).toEqual({
      ok: true,
      code: 'raw-code-4',
      state: 'st-123',
    })
  })

  it('贴错了要说清楚：空的、拒绝授权、没有授权码、地址不完整、带空格', () => {
    expect(parseCallback('  ', AUTH_URL)).toEqual({
      ok: false,
      error: '贴上跳转以后的完整地址，或者只贴授权码',
    })
    expect(
      parseCallback(
        'https://example.test/callback?error=access_denied&error_description=用户拒绝&state=st-123',
        AUTH_URL,
      ),
    ).toEqual({ ok: false, error: 'HDHive 没有给授权：用户拒绝' })
    expect(parseCallback('https://example.test/callback?error=access_denied', AUTH_URL)).toEqual({
      ok: false,
      error: 'HDHive 没有给授权：access_denied',
    })
    expect(parseCallback('https://example.test/callback?state=st-123', AUTH_URL)).toEqual({
      ok: false,
      error: '这个地址里没有授权码，要贴同意授权以后跳转到的那个地址',
    })
    expect(parseCallback('https://exa mple.test/callback?code=x', AUTH_URL)).toEqual({
      ok: false,
      error: '贴的地址不完整，再复制一次地址栏',
    })
    expect(parseCallback('two words', AUTH_URL)).toEqual({
      ok: false,
      error: '授权码里不能有空格，贴的可能不对',
    })
  })

  it('授权页地址里没有 state 时不能只贴授权码', () => {
    const bare = 'https://re0.me/openapi/authorize?client_id=snh-app'
    const error = '这次授权的地址里没有 state，请重新授权'
    expect(parseCallback('raw-code', bare)).toEqual({ ok: false, error })
    expect(parseCallback('https://example.test/callback?code=c', bare)).toEqual({
      ok: false,
      error,
    })
    expect(parseCallback('https://example.test/callback?code=c&state=s', bare)).toEqual({
      ok: true,
      code: 'c',
      state: 's',
    })
  })
})

describe('授权状态', () => {
  it('每种状态一句话；已授权写账号和权限', () => {
    const line = (a: Partial<Re0Account>, live = false) => accountLine(makeRe0Account(a), live)
    expect(line({ state: 'unconfigured' })).toBe(
      '还没配好授权应用：要填应用 ID、回调地址和应用密钥',
    )
    expect(line({ state: 'disconnected', reason: null })).toBe('还没授权 HDHive 账号')
    expect(line({ state: 'authorizing' }, true)).toBe('正在授权：按下面的步骤做完')
    expect(line({ state: 'authorizing' })).toContain('重新点「重新授权」')
    expect(accountLine(READY, false)).toBe('已授权账号 ••••142，权限：搜索、解锁')
    expect(line({ state: 'ready', masked_identity: null, scopes: ['other'] })).toBe(
      '已授权账号，权限：other',
    )
    expect(line({ state: 'ready', masked_identity: null, scopes: [] })).toBe('已授权账号')
    expect(line({ state: 'reauth_required', reason: 'RE0_APPLICATION_CHANGED' })).toBe(
      '要重新授权：HDHive 应用配置变了，要重新授权',
    )
    expect(line({ state: 'reauth_required', reason: null })).toBe('要重新授权：授权失效了')
    expect(line({ state: 'error', reason: 'SEARCH_PROTOCOL_UNVERIFIED' })).toContain(
      '用不了：这个站的官方接口还没核实',
    )
    expect(line({ state: 'error', reason: null })).toBe('用不了：原因不明')
  })

  it('能不能授权、能不能断开', () => {
    const states: Re0Account['state'][] = [
      'unconfigured',
      'disconnected',
      'authorizing',
      'ready',
      'reauth_required',
      'error',
    ]
    expect(states.filter((state) => canAuthorize(makeRe0Account({ state })))).toEqual([
      'disconnected',
      'authorizing',
      'reauth_required',
    ])
    expect(states.filter((state) => canDisconnect(makeRe0Account({ state })))).toEqual([
      'authorizing',
      'ready',
      'reauth_required',
    ])
    expect(canDisconnect(makeRe0Account({ state: 'error', masked_identity: '••••142' }))).toBe(true)
  })
})

describe('NativeRe0OAuthCard：授权应用和密钥', () => {
  it('没配应用：写明要填什么，不给授权按钮', async () => {
    const { w } = setup(view(7), makeRe0Account())
    await flushPromises()
    expect(w.get('[data-role="re0-account"]').text()).toBe(
      '还没配好授权应用：要填应用 ID、回调地址和应用密钥',
    )
    expect(w.get('.cfg-badge').text()).toBe('没配应用')
    expect(w.find('[data-action="authorize"]').exists()).toBe(false)
    expect(w.find('[data-action="disconnect"]').exists()).toBe(false)
    expect(w.get('[data-role="secret-status"]').text()).toContain('还没保存')
    expect(w.find('[data-action="revoke-secret"]').exists()).toBe(false)
    expect(w.get('[data-action="save-secret"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-action="save-app"]').attributes('disabled')).toBeDefined()
  })

  it('保存应用 ID 和回调地址：交 search.re0，带配置的版本号；存完重读授权状态', async () => {
    const { w, calls } = setup(view(7), makeRe0Account(), {
      [`PATCH ${CONFIG}`]: () => ok(view(8, APP)),
    })
    await flushPromises()
    await w.get('#native-re0-client').setValue('snh-app')
    await w.get('#native-re0-redirect').setValue(' https://example.test/callback ')
    await w.get('[data-action="save-app"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({
      expected_revision: 7,
      patch: { search: { re0: APP } },
    })
    expect(toasts()).toContain('已保存 HDHive 授权应用')
    expect(reads(calls, ACCOUNT)).toBe(2)
  })

  it('回调地址不对：点保存才标红，不发请求', async () => {
    const { w, calls } = setup(view(7), makeRe0Account())
    await flushPromises()
    await w.get('#native-re0-redirect').setValue('example.test/callback')
    expect(w.text()).not.toContain('不能带 ? 和 #')
    await w.get('[data-action="save-app"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('填 http:// 或 https:// 开头的完整地址，不能带 ? 和 #')
    expect(w.get('#native-re0-redirect').attributes('aria-invalid')).toBe('true')
    expect(writes(calls)).toHaveLength(0)
  })

  it('已授权时改了应用信息：提醒存了要重新授权', async () => {
    const { w } = setup(view(7, APP, true), READY)
    await flushPromises()
    expect(w.text()).not.toContain('已授权的账号要重新授权')
    await w.get('#native-re0-client').setValue('other-app')
    expect(w.get('[data-role="app-hint"]').text()).toBe(
      '改了应用信息，存了以后已授权的账号要重新授权',
    )

    // 还没授权过就不用提醒
    const fresh = setup(view(7, APP, true), makeRe0Account({ state: 'disconnected', reason: null }))
    await flushPromises()
    await fresh.w.get('#native-re0-client').setValue('other-app')
    expect(fresh.w.find('[data-role="app-hint"]').exists()).toBe(false)
  })

  it('保存密钥：交给凭据接口（带配置的版本号），存完清空输入框、重读配置和授权状态', async () => {
    let configs = 0
    const { w, calls } = setup(view(7, APP), makeRe0Account({ state: 'unconfigured' }), {
      [`GET ${CONFIG}`]: () => ok(configs++ === 0 ? view(7, APP) : view(8, APP, true)),
      [`POST ${CREDENTIAL}`]: () => ok({ revision: 8, configured: true }),
    })
    await flushPromises()
    const input = w.get('#native-re0-secret')
    expect(input.attributes('type')).toBe('password')
    expect(input.attributes('autocomplete')).toBe('new-password')
    await input.setValue(`  ${SECRET} `)
    await w.get('[data-action="save-secret"]').trigger('click')
    await flushPromises()
    const [write] = writes(calls)
    expect(write.path).toBe(CREDENTIAL)
    expect(write.body).toEqual({ expected_revision: 7, secret: { app_secret: SECRET } })
    expect(write.key).toBeTruthy()
    expect((w.get('#native-re0-secret').element as HTMLInputElement).value).toBe('')
    expect(toasts()).toContain('已保存 HDHive 应用密钥')
    expect(reads(calls, CONFIG)).toBe(2)
    expect(reads(calls, ACCOUNT)).toBe(2)
    expect(w.get('[data-role="secret-status"]').text()).toContain('已保存')
  })

  it('密钥没收到结果：可以用同一个请求再试，密钥不落盘', async () => {
    let attempts = 0
    const { w, calls } = setup(view(7, APP), makeRe0Account(), {
      [`POST ${CREDENTIAL}`]: () => {
        if (attempts++ === 0) throw new TypeError('Failed to fetch')
        return ok({ revision: 8, configured: true })
      },
    })
    await flushPromises()
    await w.get('#native-re0-secret').setValue(SECRET)
    await w.get('[data-action="save-secret"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('保存 HDHive 应用密钥')
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '').not.toContain(SECRET)
    await w.get('[data-role="secret"] [data-action="resend"]').trigger('click')
    await flushPromises()
    const [first, second] = writes(calls)
    expect(second.key).toBe(first.key)
    expect(second.body).toEqual(first.body)
    expect(toasts()).toContain('已保存 HDHive 应用密钥')
    expect(w.find('[data-role="secret"] .m-unknown-outcome').exists()).toBe(false)
  })

  it('密钥没收到结果，点「我已核对」：提示收起，待核对记录也删掉', async () => {
    const { w } = setup(view(7, APP), makeRe0Account(), {
      [`POST ${CREDENTIAL}`]: () => {
        throw new TypeError('Failed to fetch')
      },
    })
    await flushPromises()
    await w.get('#native-re0-secret').setValue(SECRET)
    await w.get('[data-action="save-secret"]').trigger('click')
    await flushPromises()
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '').toContain('保存 HDHive 应用密钥')
    await w.get('[data-role="secret"] [data-action="dismiss"]').trigger('click')
    expect(w.find('[data-role="secret"] .m-unknown-outcome').exists()).toBe(false)
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '').not.toContain('保存 HDHive 应用密钥')
  })

  it('密钥被拒：写后端的原因', async () => {
    const { w } = setup(view(7, APP), makeRe0Account(), {
      [`POST ${CREDENTIAL}`]: () =>
        fail('VALIDATION_ERROR', 'No usable search credential was supplied', 422),
    })
    await flushPromises()
    await w.get('#native-re0-secret').setValue(SECRET)
    await w.get('[data-action="save-secret"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="secret"]').text()).toContain(
      '填写的内容不符合要求：No usable search credential was supplied',
    )
  })

  it('密钥 409：重读配置，写明再点一次，输入框里的密钥留着', async () => {
    const { w, calls } = setup(view(7, APP), makeRe0Account(), {
      [`POST ${CREDENTIAL}`]: () =>
        fail('REVISION_CONFLICT', '配置版本已变化', 409, { current_revision: 8 }),
    })
    await flushPromises()
    await w.get('#native-re0-secret').setValue(SECRET)
    await w.get('[data-action="save-secret"]').trigger('click')
    await flushPromises()
    expect(reads(calls, CONFIG)).toBe(2)
    expect(w.get('[data-role="secret"]').text()).toContain('配置刚被改过，已重新读取，请再点一次')
    expect((w.get('#native-re0-secret').element as HTMLInputElement).value).toBe(SECRET)
  })

  it('撤销密钥：要确认，交现在的密钥引用', async () => {
    const { w, calls } = setup(
      view(7, { ...APP, credential_ref: 'sec_re0_ref' }, true),
      makeRe0Account({ state: 'disconnected', reason: null }),
      { [`POST ${REVOKE}`]: () => ok({ revision: 8, configured: false }) },
    )
    await flushPromises()
    expect(w.get('[data-role="secret-status"]').text()).toContain('已保存')
    const { state, answer } = useConfirm()
    void w.get('[data-action="revoke-secret"]').trigger('click')
    await flushPromises()
    expect(state.title).toBe('撤销 HDHive 应用密钥？')
    answer(false)
    await flushPromises()
    expect(writes(calls)).toHaveLength(0)

    void w.get('[data-action="revoke-secret"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({
      path: REVOKE,
      body: { expected_revision: 7, secret_ref: 'sec_re0_ref' },
    })
    expect(toasts()).toContain('已撤销 HDHive 应用密钥')
  })

  it('官方接口没核实：显眼地写明暂时用不了、先用别的搜索方式', async () => {
    const { w } = setup(
      view(7, { ...APP, credential_ref: 'sec_re0_ref' }, true),
      makeRe0Account({ state: 'error', reason: 'SEARCH_PROTOCOL_UNVERIFIED' }),
    )
    await flushPromises()
    expect(w.get('[data-role="unverified"]').text()).toContain('官方接口暂时用不了')
    expect(w.get('[data-role="unverified"]').text()).toContain('「网页」或「Telegram Bot」')
    expect(w.find('[data-action="authorize"]').exists()).toBe(false)

    const plain = setup(view(7), makeRe0Account())
    await flushPromises()
    expect(plain.w.find('[data-role="unverified"]').exists()).toBe(false)
  })

  it('读不到配置：显示原因，可以重新读取', async () => {
    let n = 0
    const { w } = setup(view(7), makeRe0Account(), {
      [`GET ${CONFIG}`]: () =>
        n++ === 0 ? fail('MEDIA_RUNTIME_UNAVAILABLE', '配置读不出来', 503) : ok(view(7, APP)),
    })
    await flushPromises()
    expect(w.text()).toContain('配置读不出来')
    expect(w.find('#native-re0-client').exists()).toBe(false)
    await w.get('[data-action="reload"]').trigger('click')
    await flushPromises()
    expect((w.get('#native-re0-client').element as HTMLInputElement).value).toBe('snh-app')
  })

  it('读不到授权状态：显示原因，可以重新读取', async () => {
    let n = 0
    const { w } = setup(view(7), makeRe0Account(), {
      [`GET ${ACCOUNT}`]: () =>
        n++ === 0 ? fail('MEDIA_RUNTIME_UNAVAILABLE', '媒体工作流尚未就绪', 503) : ok(READY),
    })
    await flushPromises()
    expect(w.text()).toContain('媒体工作流尚未就绪')
    await w.get('[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="re0-account"]').text()).toContain('已授权账号 ••••142')
  })
})

describe('NativeRe0OAuthCard：账号授权', () => {
  const authorized = (account: Re0Account) => ({
    [`POST ${AUTHORIZE}`]: () => ok(makeRe0Authorization({ challenge_revision: 1 }), 202),
    [`GET ${ACCOUNT}`]: (() => {
      let n = 0
      return () =>
        ok(
          n++ === 0
            ? account
            : { ...account, state: 'authorizing', account_revision: account.account_revision + 1 },
        )
    })(),
  })

  it('去授权 → 打开授权页 → 贴回跳转地址 → 已授权', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null, account_revision: 3 })
    const { w, calls } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => ok(READY),
    })
    await flushPromises()
    expect(w.get('[data-action="authorize"]').text()).toBe('去授权')
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({ path: AUTHORIZE, body: { expected_revision: 3 } })
    const link = w.get('[data-role="challenge"] a')
    expect(link.attributes('href')).toBe(AUTH_URL)
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toBe('noopener noreferrer')
    expect(w.get('[data-role="challenge"]').text()).toContain('前有效')
    expect(w.get('[data-role="re0-account"]').text()).toBe('正在授权：按下面的步骤做完')
    expect(w.find('[data-action="authorize"]').exists()).toBe(false)

    await w
      .get('#native-re0-callback')
      .setValue('https://example.test/callback?code=c-9&state=st-123')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[1]).toMatchObject({
      path: CONFIRM,
      body: {
        challenge_id: 're0ch_0f1e2d3c4b5a',
        code: 'c-9',
        state: 'st-123',
        expected_revision: 1,
      },
    })
    expect(toasts()).toContain('已授权 HDHive 账号 ••••142')
    expect(w.find('[data-role="challenge"]').exists()).toBe(false)
    expect(w.get('[data-role="re0-account"]').text()).toBe('已授权账号 ••••142，权限：搜索、解锁')
    expect(w.get('.cfg-badge').text()).toBe('已授权')
  })

  it('贴的地址 state 不对：就地说明，不发请求；取消就收起', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w, calls } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => fail('UPSTREAM_ERROR', 'boom', 502),
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('[data-action="confirm"]').trigger('click')
    expect(w.get('[data-role="callback-error"]').text()).toBe(
      '贴上跳转以后的完整地址，或者只贴授权码',
    )
    await w.get('#native-re0-callback').setValue('https://example.test/callback?code=c&state=nope')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="callback-error"]').text()).toContain('state 对不上')
    expect(writes(calls)).toHaveLength(1)
    // 取消再发起：上一次的输入和提示都不留
    await w.get('[data-action="cancel-authorize"]').trigger('click')
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect((w.get('#native-re0-callback').element as HTMLInputElement).value).toBe('')
    expect(w.find('[data-role="callback-error"]').exists()).toBe(false)
    await w.get('[data-action="confirm"]').trigger('click')
    expect(w.find('[data-role="callback-error"]').exists()).toBe(true)
    await w
      .get('#native-re0-callback')
      .setValue('https://example.test/callback?code=c&state=st-123')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-role="callback-error"]').exists()).toBe(false)
    expect(w.text()).toContain('完成授权失败：上游服务没有完成请求')
    await w.get('[data-action="cancel-authorize"]').trigger('click')
    expect(w.find('[data-role="challenge"]').exists()).toBe(false)
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect((w.get('#native-re0-callback').element as HTMLInputElement).value).toBe('')
    expect(w.find('[data-role="callback-error"]').exists()).toBe(false)
    expect(w.text()).not.toContain('完成授权失败')
  })

  it('授权已过期：收起这次授权、重读状态、写明重新授权', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w, calls } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () =>
        fail('RE0_CHALLENGE_EXPIRED', 'HDHive OAuth challenge has expired', 409),
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('raw-code')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-role="challenge"]').exists()).toBe(false)
    expect(w.text()).toContain('这次授权已经失效（超过 10 分钟，或者已经重新发起过），请重新授权')
    expect(reads(calls, ACCOUNT)).toBe(3)

    // 换了管理员或授权被别处重新发起时后端回 404
    const gone = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => fail('NOT_FOUND', 'HDHive OAuth challenge was not found', 404),
    })
    await flushPromises()
    await gone.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await gone.w.get('#native-re0-callback').setValue('raw-code')
    await gone.w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(gone.w.find('[data-role="challenge"]').exists()).toBe(false)
    expect(gone.w.text()).toContain('这次授权已经失效')
  })

  it('后端说 state 不对（422 没有字段）：就地说明', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => fail('VALIDATION_ERROR', 'HDHive OAuth state did not match', 422),
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('raw-code')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="callback-error"]').text()).toBe(
      'state 对不上：贴的不是这一次授权跳转到的地址',
    )
    expect(w.find('[data-role="challenge"]').exists()).toBe(true)

    const long = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () =>
        fail('VALIDATION_ERROR', 'Request validation failed', 422, {
          fields: [{ loc: ['body', 'code'], type: 'string_too_long' }],
        }),
    })
    await flushPromises()
    await long.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await long.w.get('#native-re0-callback').setValue('raw-code')
    await long.w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(long.w.get('[data-role="callback-error"]').text()).toBe(
      '贴的内容太长或格式不对，要贴跳转以后地址栏里的地址',
    )
  })

  it('换令牌没成功（回的状态不是已授权）：写明要重新授权', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () =>
        ok(makeRe0Account({ state: 'reauth_required', reason: 'RE0_EXCHANGE_OUTCOME_UNKNOWN' })),
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('raw-code')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain(
      '授权没完成：用授权码换令牌没成功（授权码可能过期、用过了，或者连不上 HDHive）。请重新授权',
    )
    expect(w.get('[data-action="authorize"]').text()).toBe('重新授权')
  })

  it('完成授权没收到结果：同一个请求再试，授权码不落盘', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    let attempts = 0
    const { w, calls } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => {
        if (attempts++ === 0) throw new TypeError('Failed to fetch')
        return ok(READY)
      },
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('code-gzq-1')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '').not.toContain('code-gzq-1')
    await w.get('[data-role="account"] [data-action="resend"]').trigger('click')
    await flushPromises()
    const confirms = writes(calls).filter((c) => c.path === CONFIRM)
    expect(confirms).toHaveLength(2)
    expect(confirms[1].key).toBe(confirms[0].key)
    expect(toasts()).toContain('已授权 HDHive 账号 ••••142')
    expect(w.find('[data-role="account"] .m-unknown-outcome').exists()).toBe(false)
  })

  it('再试一次时这次授权已失效：没收到结果的提示收起，写明失效', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    let attempts = 0
    const { w } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => {
        if (attempts++ === 0) throw new TypeError('Failed to fetch')
        return fail('RE0_CHALLENGE_EXPIRED', 'expired', 409)
      },
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('raw-code')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    await w.get('[data-role="account"] [data-action="resend"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-role="account"] .m-unknown-outcome').exists()).toBe(false)
    expect(w.text()).toContain('这次授权已经失效')
  })

  it('完成授权没收到结果，点「我已核对」：提示收起，待核对记录也删掉', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => {
        throw new TypeError('Failed to fetch')
      },
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('raw-code')
    await w.get('[data-action="confirm"]').trigger('click')
    await flushPromises()
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '').toContain('完成 HDHive 授权')
    await w.get('[data-role="account"] [data-action="dismiss"]').trigger('click')
    expect(w.find('[data-role="account"] .m-unknown-outcome').exists()).toBe(false)
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '').not.toContain('完成 HDHive 授权')
  })

  it('去授权连点两下只发一次', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w, calls } = setup(view(7, APP, true), account, authorized(account))
    await flushPromises()
    const button = w.get('[data-action="authorize"]')
    void button.trigger('click')
    void button.trigger('click')
    await flushPromises()
    expect(writes(calls).filter((c) => c.path === AUTHORIZE)).toHaveLength(1)
  })

  it('完成授权连点两下只发一次', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w, calls } = setup(view(7, APP, true), account, {
      ...authorized(account),
      [`POST ${CONFIRM}`]: () => ok(READY),
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    await w.get('#native-re0-callback').setValue('raw-code')
    const button = w.get('[data-action="confirm"]')
    void button.trigger('click')
    void button.trigger('click')
    await flushPromises()
    expect(writes(calls).filter((c) => c.path === CONFIRM)).toHaveLength(1)
  })

  it('别的管理员正在授权、版本冲突、接口没核实：各写原因', async () => {
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const busy = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () => fail('RE0_CHALLENGE_BUSY', 'busy', 409),
    })
    await flushPromises()
    await busy.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(busy.w.text()).toContain('另一个管理员正在授权 HDHive，等他做完或者 10 分钟后过期再试')

    let tries = 0
    const stale = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () =>
        tries++ === 0 ? fail('REVISION_CONFLICT', 'changed', 409) : ok(makeRe0Authorization(), 202),
    })
    await flushPromises()
    await stale.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(stale.w.text()).toContain(
      '授权状态刚变过（可能在别的页面操作过），已重新读取，请再点一次',
    )
    expect(reads(stale.calls, ACCOUNT)).toBe(2)
    await stale.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(stale.w.text()).not.toContain('授权状态刚变过')
    expect(stale.w.find('[data-role="challenge"]').exists()).toBe(true)

    const unverified = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () => fail('SEARCH_PROTOCOL_UNVERIFIED', 'unverified', 409),
    })
    await flushPromises()
    await unverified.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(unverified.w.text()).toContain('发起授权失败：这个站的官方接口还没核实')
    expect(reads(unverified.calls, ACCOUNT)).toBe(2)

    const keyless = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () => fail('CREDENTIAL_UNAVAILABLE', 'gone', 409),
    })
    await flushPromises()
    await keyless.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(keyless.w.text()).toContain('发起授权失败：缺少可用的凭据')

    const invalid = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () => fail('VALIDATION_ERROR', 'bad revision', 422),
    })
    await flushPromises()
    await invalid.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(invalid.w.text()).toContain('发起授权失败：填写的内容不符合要求：bad revision')

    const other = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () => fail('UPSTREAM_ERROR', 'boom', 502),
    })
    await flushPromises()
    await other.w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(other.w.text()).toContain('发起授权失败：上游服务没有完成请求')
  })

  it('发起授权以后重读状态失败：写明读不到，授权步骤照样显示', async () => {
    let n = 0
    const account = makeRe0Account({ state: 'disconnected', reason: null })
    const { w } = setup(view(7, APP, true), account, {
      [`POST ${AUTHORIZE}`]: () => ok(makeRe0Authorization(), 202),
      [`GET ${ACCOUNT}`]: () =>
        n++ === 0 ? ok(account) : fail('MEDIA_RUNTIME_UNAVAILABLE', '后端在重启', 503),
    })
    await flushPromises()
    await w.get('[data-action="authorize"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-role="account"]').text()).toContain('重新读取授权状态失败')
    expect(w.find('[data-role="challenge"]').exists()).toBe(true)
  })

  it('有一次授权没做完（刷新后接不上）：按钮写「重新授权」', async () => {
    const { w } = setup(view(7, APP, true), makeRe0Account({ state: 'authorizing', reason: null }))
    await flushPromises()
    expect(w.get('[data-role="re0-account"]').text()).toContain('刷新或换了页面就接不上了')
    expect(w.get('[data-action="authorize"]').text()).toBe('重新授权')
    expect(w.find('[data-role="challenge"]').exists()).toBe(false)
  })

  it('断开：要确认，交账号的版本号；断开以后回到没授权', async () => {
    const { w, calls } = setup(view(7, APP, true), READY, {
      [`POST ${DISCONNECT}`]: () =>
        ok({
          ...makeRe0Account({ state: 'disconnected', reason: null, account_revision: 5 }),
          remote_revocation: 'not_requested',
        }),
    })
    await flushPromises()
    expect(w.find('[data-action="authorize"]').exists()).toBe(false)
    const { state, answer } = useConfirm()
    void w.get('[data-action="disconnect"]').trigger('click')
    await flushPromises()
    expect(state.title).toBe('断开 HDHive 授权？')
    expect(state.message).toContain('HDHive 那边的授权不会撤销')
    answer(false)
    await flushPromises()
    expect(writes(calls)).toHaveLength(0)
    void w.get('[data-action="disconnect"]').trigger('click')
    await flushPromises()
    answer(true)
    await flushPromises()
    expect(writes(calls)[0]).toMatchObject({ path: DISCONNECT, body: { expected_revision: 4 } })
    expect(toasts()).toContain(
      '已断开 HDHive 授权：只删了本机的令牌，HDHive 那边的授权要去站点上取消',
    )
    expect(w.get('[data-role="re0-account"]').text()).toBe('还没授权 HDHive 账号')
    expect(w.find('[data-action="disconnect"]').exists()).toBe(false)
  })

  it('别的卡片存了配置（版本号变了）：重读授权状态', async () => {
    let configs = 0
    const { w, calls } = setup(view(7, APP), makeRe0Account(), {
      [`GET ${CONFIG}`]: () => ok(configs++ === 0 ? view(7, APP) : view(9, APP)),
    })
    await flushPromises()
    expect(reads(calls, ACCOUNT)).toBe(1)
    // 同一页的另一张卡片存过：共用的配置换成新版本
    await useNativeConfig().load()
    await flushPromises()
    expect(reads(calls, ACCOUNT)).toBe(2)
    expect(w.get('.native-rev').text()).toBe('配置版本 9')
  })
})
