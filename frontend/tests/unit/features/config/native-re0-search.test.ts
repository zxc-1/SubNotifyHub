// HDHive 面板「订阅搜索」里的搜索方式卡片：搜索方式、Bot 用户名、解锁预算（PATCH /config 的 search.re0），
// 和现在能不能搜（GET /search/sources 里 re0 那一行）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import NativeRe0SearchCard from '@/features/config/components/native/NativeRe0SearchCard.vue'
import {
  re0EffectiveMode,
  re0SearchSection,
  type Re0SearchDraft,
} from '@/features/config/components/native/re0View'
import type { ConfigView, MediaConfig } from '@/types/media'
import { makeConfigView } from '../../../fixtures/media/settings'
import { fail, ok, routeFetch, writes, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const CONFIG = '/api/media/config'
const SOURCES = '/api/media/search/sources'

const RE0 = {
  access_mode: 'auto',
  base_url: 'https://re0.me',
  bot_username: null,
  client_id: null,
  credential_ref: null,
  protocol: 'hdhive_openapi_oauth',
  redirect_uri: null,
  unlock: { enabled: false, max_points_per_run: 0, max_unlocks_per_run: 0 },
}

function view(revision: number, re0: Record<string, unknown> = {}): ConfigView {
  const base = makeConfigView(revision)
  return {
    ...base,
    values: {
      ...base.values,
      search: { ...base.values.search, re0: { ...RE0, ...re0 } },
    } as MediaConfig,
  }
}

function source(overrides: Record<string, unknown> = {}) {
  return {
    id: 're0',
    in_plan: true,
    enabled: true,
    order: 3,
    available: true,
    reason: null,
    resource_kinds: ['share', 'magnet'],
    access_mode: 'web',
    user_entry_url: 'https://re0.me/search?keyword=',
    supports_keywords: true,
    supports_tmdb_id: false,
    supports_pagination: false,
    credentials_required: false,
    unlock_ready: false,
    actions: ['open_website'],
    ...overrides,
  }
}

function setup(config: ConfigView, routes: Record<string, Handler> = {}) {
  const calls = routeFetch(fetchMock, {
    [`GET ${CONFIG}`]: () => ok(config),
    [`GET ${SOURCES}`]: () =>
      ok({
        // 真实列表里 HDHive 前后还有别的来源
        items: [source({ id: 'tg_public', access_mode: null, user_entry_url: null }), source()],
        next_cursor: null,
        total: 2,
      }),
    ...routes,
  })
  const w = mount(NativeRe0SearchCard, {
    global: { plugins: [createPinia()], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  return { w, calls }
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => {
  useToast().items.splice(0)
  vi.unstubAllGlobals()
})

describe('re0SearchSection', () => {
  const read = (re0: Record<string, unknown> = {}) => re0SearchSection.read(view(1, re0).values)

  it('配置里没有 search.re0 时按后端的默认值（自动、不解锁）', () => {
    expect(re0SearchSection.read(makeConfigView(1).values)).toEqual({
      mode: 'auto',
      bot: '',
      unlock: false,
      points: '0',
      unlocks: '0',
    })
  })

  it('草稿：搜索方式、Bot（没填是空）、解锁预算写成文字', () => {
    expect(
      read({ unlock: { enabled: true, max_points_per_run: 50, max_unlocks_per_run: 3 } }),
    ).toEqual({ mode: 'auto', bot: '', unlock: true, points: '50', unlocks: '3' })
  })

  it('只交改过的；Bot 去掉空格，空的交 null；预算只交改过的那一项', () => {
    const base = read({ bot_username: 'HDHiveBot' })
    const draft: Re0SearchDraft = { ...base }
    expect(re0SearchSection.patch(base, draft)).toBeNull()
    draft.mode = 'telegram_bot'
    draft.bot = '   '
    draft.points = '20'
    expect(re0SearchSection.patch(base, draft)).toEqual({
      search: {
        re0: {
          access_mode: 'telegram_bot',
          bot_username: null,
          unlock: { max_points_per_run: 20 },
        },
      },
    })
    const other: Re0SearchDraft = { ...base, bot: ' @MyHiveBot ', unlock: true, unlocks: '2' }
    expect(re0SearchSection.patch(base, other)).toEqual({
      search: {
        re0: { bot_username: '@MyHiveBot', unlock: { enabled: true, max_unlocks_per_run: 2 } },
      },
    })
  })

  it('校验：Bot 用户名 5–32 位、字母开头；预算是不小于 0 的整数', () => {
    const ok = read()
    expect(re0SearchSection.validate!(ok)).toEqual({})
    expect(re0SearchSection.validate!({ ...ok, bot: 'ab' }).bot).toBe(
      '字母开头，5–32 位字母、数字或下划线，前面可以带 @',
    )
    expect(re0SearchSection.validate!({ ...ok, bot: '1HiveBot' }).bot).toBeDefined()
    expect(re0SearchSection.validate!({ ...ok, bot: ' @HDHiveBot ' }).bot).toBeUndefined()
    expect(re0SearchSection.validate!({ ...ok, points: '-1', unlocks: '1.5' })).toEqual({
      points: '填 0 或正整数',
      unlocks: '填 0 或正整数',
    })
    expect(re0SearchSection.validate!({ ...ok, points: '' }).points).toBe('填 0 或正整数')
  })
})

describe('re0EffectiveMode：HDHive 实际走哪种方式（和后端 site_access_mode 一样）', () => {
  it('选了网页、Telegram Bot、官方接口就是那个，配了什么都不影响', () => {
    const app = { client_id: 'snh-app', bot_username: 'MyHiveBot', credential_ref: 'sec_ref' }
    expect(re0EffectiveMode({ access_mode: 'web', ...app })).toBe('web')
    expect(re0EffectiveMode({ access_mode: 'telegram_bot' })).toBe('telegram_bot')
    expect(re0EffectiveMode({ access_mode: 'api' })).toBe('api')
  })

  it('自动：配了 Bot 用户名走 Bot；应用 ID、回调地址、密钥填了任何一项走官方接口；都没有走网页', () => {
    expect(
      re0EffectiveMode({ access_mode: 'auto', bot_username: 'MyHiveBot', client_id: 'x' }),
    ).toBe('telegram_bot')
    expect(re0EffectiveMode({ access_mode: 'auto', client_id: 'snh-app' })).toBe('api')
    expect(re0EffectiveMode({ access_mode: 'auto', redirect_uri: 'https://example.test/cb' })).toBe(
      'api',
    )
    expect(re0EffectiveMode({ access_mode: 'auto', credential_ref: 'sec_ref' })).toBe('api')
    expect(re0EffectiveMode({ access_mode: 'auto', bot_username: null, client_id: null })).toBe(
      'web',
    )
    // 配置里没有 search.re0：后端默认是自动、什么都没配
    expect(re0EffectiveMode({})).toBe('web')
    expect(re0EffectiveMode(undefined)).toBe('web')
  })
})

describe('NativeRe0SearchCard', () => {
  it('显示搜索方式和现在能不能搜（站点入口）', async () => {
    const { w } = setup(view(7))
    await flushPromises()
    expect(w.get('[data-action="save-search"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-field="native-re0-mode"] [aria-checked="true"]').text()).toContain('自动')
    // 「自动」的说明和 re0EffectiveMode 一样：没配 Bot 时，授权应用填了任何一项就改走官方接口
    expect(w.text()).toContain(
      '没配 Bot、但下面授权卡片里的应用 ID、回调地址、密钥填了任何一项，就走官方接口',
    )
    expect(w.get('[data-role="re0-status"]').text()).toContain('现在走网页，可以搜')
    expect(w.get('[data-role="re0-status"] a').attributes('href')).toBe(
      'https://re0.me/search?keyword=',
    )
  })

  it('来源不可用：写原因；不在搜索来源里：写明要去资源搜索里加', async () => {
    const off = setup(view(7), {
      [`GET ${SOURCES}`]: () =>
        ok({
          items: [
            source({ available: false, reason: 'SEARCH_AUTH_REQUIRED', user_entry_url: null }),
          ],
          next_cursor: null,
          total: 1,
        }),
    })
    await flushPromises()
    expect(off.w.get('[data-role="re0-status"]').text()).toContain('用不了：搜索来源要先登录或授权')

    const absent = setup(view(7), {
      [`GET ${SOURCES}`]: () =>
        ok({ items: [source({ in_plan: false, enabled: false })], next_cursor: null, total: 1 }),
    })
    await flushPromises()
    // 指向集成总线的「资源搜索」面板；HDHive 面板里这一块叫「订阅搜索」，不能和它同名
    expect(absent.w.get('[data-role="re0-status"]').text()).toBe(
      '没在搜索来源里：订阅不会搜 HDHive，要先在集成总线的「资源搜索」面板里打开它',
    )

    const paused = setup(view(7), {
      [`GET ${SOURCES}`]: () =>
        ok({ items: [source({ in_plan: true, enabled: false })], next_cursor: null, total: 1 }),
    })
    await flushPromises()
    expect(paused.w.get('[data-role="re0-status"]').text()).toContain('在搜索来源里关着')
  })

  it('改搜索方式和 Bot 后保存：交 search.re0，带配置的版本号；存完重读来源状态', async () => {
    const { w, calls } = setup(view(7), {
      [`PATCH ${CONFIG}`]: () =>
        ok(view(8, { access_mode: 'telegram_bot', bot_username: 'HDHiveBot' })),
    })
    await flushPromises()
    const radios = w.findAll('[data-field="native-re0-mode"] [role="radio"]')
    await radios[2].trigger('click')
    await w.get('#native-re0-bot').setValue('HDHiveBot')
    await w.get('[data-action="save-search"]').trigger('click')
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({
      expected_revision: 7,
      patch: { search: { re0: { access_mode: 'telegram_bot', bot_username: 'HDHiveBot' } } },
    })
    expect(useToast().items.map((t) => t.message)).toContain('已保存 HDHive 的搜索方式和解锁预算')
    expect(calls.filter((c) => c.path === SOURCES)).toHaveLength(2)
  })

  it('解锁预算：关着时数字框不能改；格式不对点保存才标红', async () => {
    const { w, calls } = setup(view(7))
    await flushPromises()
    expect(w.get('#native-re0-points').attributes('disabled')).toBeDefined()
    await w.get('[data-field="native-re0-unlock"]').trigger('click')
    expect(w.get('#native-re0-points').attributes('disabled')).toBeUndefined()
    await w.get('#native-re0-points').setValue('-5')
    expect(w.text()).not.toContain('填 0 或正整数')
    await w.get('[data-action="save-search"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('填 0 或正整数')
    expect(writes(calls)).toHaveLength(0)
  })

  it('读不到配置：显示原因，可以重新读取', async () => {
    let reads = 0
    const { w } = setup(view(7), {
      [`GET ${CONFIG}`]: () =>
        reads++ === 0 ? fail('MEDIA_RUNTIME_UNAVAILABLE', '媒体工作流尚未就绪', 503) : ok(view(7)),
    })
    await flushPromises()
    expect(w.text()).toContain('媒体工作流尚未就绪')
    await w.get('[data-action="reload"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-field="native-re0-mode"]').exists()).toBe(true)
  })
})
