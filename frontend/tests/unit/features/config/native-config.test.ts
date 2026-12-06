// 配置页原生卡片共用的 /config：页面里读一次放缓存，哪张卡片存了都换成新版本号；
// 每张卡片只交自己那几项（useConfigSection），409 重读后三方合并，422 对到格子，没收到结果用同一个请求再试。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { defineComponent, h } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import FieldChoice from '@/features/config/components/FieldChoice.vue'
import { useNativeConfig } from '@/features/config/components/native/nativeConfig'
import {
  useConfigSection,
  type SectionOptions,
} from '@/features/config/components/native/useConfigSection'
import { useConfigStore } from '@/features/config/store'
import type { ConfigView, MediaConfig } from '@/types/media'
import { makeConfigView } from '../../../fixtures/media/settings'
import { fail, ok, routeFetch, writes, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const CONFIG = '/api/media/config'

interface BotDraft {
  mode: string
  bot: string
}
const BOT: SectionOptions<BotDraft> = {
  read: (v: MediaConfig) => ({
    mode: v.search?.re0?.access_mode ?? 'auto',
    bot: v.search?.re0?.bot_username ?? '',
  }),
  patch: (base, draft) => {
    const re0: Record<string, unknown> = {}
    if (draft.mode !== base.mode) re0.access_mode = draft.mode
    if (draft.bot !== base.bot) re0.bot_username = draft.bot.trim() || null
    return Object.keys(re0).length ? { search: { re0 } } : null
  },
  validate: (d) => {
    const bot = d.bot.trim()
    return bot && !/^@?[A-Za-z]\w{4,31}$/.test(bot) ? { bot: '用户名格式不对' } : {}
  },
  labels: { mode: '搜索方式', bot: 'Bot 用户名' },
  fields: { 'search.re0.bot_username': 'bot', 'search.re0.access_mode': 'mode' },
  description: '保存 HDHive 搜索方式',
  saved: '已保存 HDHive 搜索方式',
}

interface BudgetDraft {
  points: number
}
const BUDGET: SectionOptions<BudgetDraft> = {
  read: (v) => ({ points: v.search?.re0?.unlock?.max_points_per_run ?? 0 }),
  patch: (base, draft) =>
    draft.points !== base.points
      ? { search: { re0: { unlock: { max_points_per_run: draft.points } } } }
      : null,
  labels: { points: '每轮最多积分' },
  description: '保存解锁预算',
  saved: '已保存解锁预算',
}

function re0View(revision: number, re0: Record<string, unknown> = {}): ConfigView {
  const base = makeConfigView(revision)
  return {
    ...base,
    values: {
      ...base.values,
      search: { ...base.values.search, re0: { ...base.values.search?.re0, ...re0 } },
    } as MediaConfig,
  }
}

let pinia: Pinia
function mountSections(routes: Record<string, Handler>) {
  const calls = routeFetch(fetchMock, routes)
  const sections: {
    bot?: ReturnType<typeof useConfigSection<BotDraft>>
    budget?: ReturnType<typeof useConfigSection<BudgetDraft>>
  } = {}
  const Host = defineComponent({
    setup() {
      sections.bot = useConfigSection(BOT)
      sections.budget = useConfigSection(BUDGET)
      return () => h('div')
    },
  })
  const w = mount(Host, {
    global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  return { w, calls, bot: sections.bot!, budget: sections.budget! }
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => {
  useToast().items.splice(0)
  vi.unstubAllGlobals()
})

describe('nativeConfig', () => {
  it('同时要读时只发一次；新版本号盖旧的，旧的不盖新的', async () => {
    const calls = routeFetch(fetchMock, { [`GET ${CONFIG}`]: () => ok(re0View(7)) })
    const Host = defineComponent({
      setup() {
        const store = useNativeConfig()
        void store.load()
        void store.load()
        return () => h('div')
      },
    })
    mount(Host, { global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } } })
    await flushPromises()
    const store = useNativeConfig()
    expect(calls.filter((c) => c.path === CONFIG)).toHaveLength(1)
    expect(store.revision).toBe(7)
    store.adopt(re0View(9))
    store.adopt(re0View(8))
    expect(store.revision).toBe(9)
  })
})

describe('useConfigSection', () => {
  it('草稿从配置来；没改时没东西可交', async () => {
    const { bot } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7, { access_mode: 'web', bot_username: null })),
    })
    await flushPromises()
    expect(bot.draft.value).toEqual({ mode: 'web', bot: '' })
    expect(bot.changed.value).toBe(false)
  })

  it('保存只交这一块改过的，带页面里最新的版本号；两块共用版本号', async () => {
    let revision = 7
    const { bot, budget, calls } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7)),
      [`PATCH ${CONFIG}`]: () => ok(re0View(++revision, { access_mode: 'telegram_bot' })),
    })
    await flushPromises()
    bot.draft.value!.mode = 'telegram_bot'
    budget.draft.value!.points = 30
    await bot.save()
    await flushPromises()
    expect(writes(calls)[0].body).toEqual({
      expected_revision: 7,
      patch: { search: { re0: { access_mode: 'telegram_bot' } } },
    })
    expect(useToast().items.map((t) => t.message)).toContain('已保存 HDHive 搜索方式')
    expect(bot.changed.value).toBe(false)
    // 另一块的改动还在，交的时候用新版本号
    expect(budget.draft.value!.points).toBe(30)
    await budget.save()
    await flushPromises()
    expect(writes(calls)[1].body).toEqual({
      expected_revision: 8,
      patch: { search: { re0: { unlock: { max_points_per_run: 30 } } } },
    })
  })

  it('本地校验没过：点了保存才显示，不发请求', async () => {
    const { bot, calls } = mountSections({ [`GET ${CONFIG}`]: () => ok(re0View(7)) })
    await flushPromises()
    bot.draft.value!.bot = 'x!'
    expect(bot.errors.value).toEqual({})
    await bot.save()
    expect(bot.errors.value).toEqual({ bot: '用户名格式不对' })
    expect(writes(calls)).toHaveLength(0)
  })

  it('版本冲突：重读，别处改的换进来，自己改的留着，两边都改的写出来', async () => {
    let reads = 0
    const { bot, calls } = mountSections({
      [`GET ${CONFIG}`]: () =>
        ok(
          reads++ === 0
            ? re0View(7, { access_mode: 'auto', bot_username: null })
            : re0View(9, { access_mode: 'web', bot_username: 'HDHiveBot' }),
        ),
      [`PATCH ${CONFIG}`]: () => fail('REVISION_CONFLICT', '配置版本已变化'),
    })
    await flushPromises()
    bot.draft.value!.mode = 'telegram_bot'
    await bot.save()
    await flushPromises()
    expect(bot.draft.value).toEqual({ mode: 'telegram_bot', bot: 'HDHiveBot' })
    expect(bot.message.value).toContain('设置刚被别处改过，已经重新读取')
    expect(bot.message.value).toContain('会用你的：搜索方式')
    expect(useNativeConfig().revision).toBe(9)
    await bot.save()
    expect(writes(calls)[1].body).toMatchObject({ expected_revision: 9 })
  })

  it('后端 422：对到格子；对不上的写成一句话', async () => {
    let n = 0
    const { bot } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7)),
      [`PATCH ${CONFIG}`]: () =>
        fail('VALIDATION_ERROR', '媒体配置校验失败', 422, {
          fields:
            n++ === 0
              ? [{ loc: ['search', 're0', 'bot_username'], type: 'string_pattern_mismatch' }]
              : [{ loc: ['search', 'tg', 'channels'], type: 'too_long' }],
        }),
    })
    await flushPromises()
    bot.draft.value!.bot = 'HDHiveBot2'
    await bot.save()
    await flushPromises()
    expect(bot.errors.value).toEqual({ bot: '格式不对' })
    expect(bot.message.value).toBe('有几项填得不对，看标红的地方')
    await bot.save()
    await flushPromises()
    expect(bot.message.value).toContain('填写的内容不符合要求')
  })

  it('保存后草稿换成后端存下的值（交的时候去掉了空格，存完不算还有改动）', async () => {
    const { bot } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7)),
      [`PATCH ${CONFIG}`]: () => ok(re0View(8, { bot_username: 'HDHiveBot' })),
    })
    await flushPromises()
    bot.draft.value!.bot = ' HDHiveBot '
    await bot.save()
    await flushPromises()
    expect(bot.draft.value!.bot).toBe('HDHiveBot')
    expect(bot.changed.value).toBe(false)
  })

  it('别的卡片存了不清掉这一块的报错', async () => {
    const { bot, budget } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7)),
      [`PATCH ${CONFIG}`]: (call) =>
        (call.body as { patch: { search: { re0: Record<string, unknown> } } }).patch.search.re0
          .bot_username
          ? fail('VALIDATION_ERROR', '媒体配置校验失败', 422, {
              fields: [{ loc: ['search', 're0', 'bot_username'], type: 'string_pattern_mismatch' }],
            })
          : ok(
              re0View(8, {
                unlock: { enabled: false, max_points_per_run: 5, max_unlocks_per_run: 0 },
              }),
            ),
    })
    await flushPromises()
    bot.draft.value!.bot = 'HDHiveBot2'
    await bot.save()
    await flushPromises()
    expect(bot.errors.value).toEqual({ bot: '格式不对' })
    budget.draft.value!.points = 5
    await budget.save()
    await flushPromises()
    expect(bot.errors.value).toEqual({ bot: '格式不对' })
  })

  it('422 没带字段：写后端的说明', async () => {
    const { bot } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7)),
      [`PATCH ${CONFIG}`]: () =>
        fail('VALIDATION_ERROR', '请使用来源凭据或账号授权接口更新密钥引用', 422),
    })
    await flushPromises()
    bot.draft.value!.mode = 'web'
    await bot.save()
    await flushPromises()
    expect(bot.message.value).toBe('填写的内容不符合要求：请使用来源凭据或账号授权接口更新密钥引用')
  })

  it('版本冲突的提示只说这一次重读里两边都改了的', async () => {
    let reads = 0
    let saves = 0
    const { bot, budget } = mountSections({
      [`GET ${CONFIG}`]: () =>
        ok(reads++ === 0 ? re0View(7) : re0View(9, { bot_username: 'HDHiveBot' })),
      [`PATCH ${CONFIG}`]: () =>
        saves++ === 0
          ? // 另一张卡片存的时候，后端回的配置里这一块的 Bot 也被别处改了
            ok(re0View(8, { bot_username: 'HDHiveBot' }))
          : fail('REVISION_CONFLICT', '配置版本已变化'),
    })
    await flushPromises()
    bot.draft.value!.bot = 'MyBot1'
    budget.draft.value!.points = 3
    await budget.save()
    await flushPromises()
    await bot.save()
    await flushPromises()
    expect(bot.message.value).toBe(
      '设置刚被别处改过，已经重新读取。你的改动还在，再点一次保存会按最新版本提交',
    )
  })

  it('没收到结果：记下来，用同一个请求再试；核对后放弃会重读', async () => {
    let attempt = 0
    const { bot, calls } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7)),
      [`PATCH ${CONFIG}`]: () => {
        if (attempt++ === 0) throw new TypeError('Failed to fetch')
        return ok(re0View(8, { access_mode: 'web' }))
      },
    })
    await flushPromises()
    bot.draft.value!.mode = 'web'
    await bot.save()
    await flushPromises()
    expect(bot.pending.value).not.toBeNull()
    await bot.resend()
    await flushPromises()
    const sent = writes(calls)
    expect(sent[1].key).toBe(sent[0].key)
    expect(bot.pending.value).toBeNull()
    expect(useNativeConfig().revision).toBe(8)
  })

  it('放弃改动：换回配置里的值', async () => {
    const { bot } = mountSections({
      [`GET ${CONFIG}`]: () => ok(re0View(7, { access_mode: 'web' })),
    })
    await flushPromises()
    bot.draft.value!.mode = 'api'
    bot.discard()
    expect(bot.draft.value).toEqual({ mode: 'web', bot: '' })
  })
})

describe('FieldChoice 的 v-model 用法', () => {
  it('给了 modelValue 就按它显示，点了只发 update:modelValue，不写配置页的改动', async () => {
    const w = mount(FieldChoice, {
      props: {
        id: 'native-re0-mode',
        label: '搜索方式',
        options: [
          { value: 'auto', label: '自动' },
          { value: 'web', label: '网页' },
        ],
        modelValue: 'auto',
      },
      global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    const store = useConfigStore(pinia)
    expect(w.get('[aria-checked="true"]').text()).toBe('自动')
    await w.findAll('[role="radio"]')[1].trigger('click')
    expect(w.emitted('update:modelValue')).toEqual([['web']])
    expect(store.isDirty).toBe(false)
    await w.setProps({ modelValue: 'web' })
    expect(w.get('[aria-checked="true"]').text()).toBe('网页')
  })

  it('正好四个选项的分段控件带 quad（窄屏排成两行两列）；别的个数和胶囊不带', () => {
    const options = (n: number) =>
      Array.from({ length: n }, (_, i) => ({ value: `v${i}`, label: `选项${i}` }))
    const group = (n: number, variant?: 'chips') =>
      mount(FieldChoice, {
        props: { id: 'x', label: '方式', options: options(n), modelValue: 'v0', variant },
        global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
      }).get('[role="radiogroup"]')
    expect([2, 3, 4, 5].map((n) => group(n).classes('quad'))).toEqual([false, false, true, false])
    expect(group(4).classes('segmented')).toBe(true)
    expect(group(4, 'chips').classes('quad')).toBe(false)
  })
})
