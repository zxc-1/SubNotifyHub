// 字段组件把「保存会被后端拒绝」的错误登记到 store：改过的字段里还有错时，底部保存条禁用「保存」，
// 写明哪一项要先改，点一下切到那个面板、聚焦那个字段；后端拒绝某个字段时也换成页面上的叫法并定位过去。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, nextTick, type VNodeChild } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import type { ServiceId } from '@/features/config/api'
import { useConfigStore } from '@/features/config/store'
import { cronError } from '@/features/config/validators'
import DirtyDock from '@/features/config/components/DirtyDock.vue'
import FieldInput from '@/features/config/components/FieldInput.vue'
import FieldTune from '@/features/config/components/FieldTune.vue'
import WebhookPanel from '@/features/config/components/panels/WebhookPanel.vue'
import TelegramPanel from '@/features/config/components/panels/TelegramPanel.vue'

const SAVE = 'POST /admin/api/config/save'
const replies = new Map<string, () => Response>()

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

// 没单独设置的请求一律回空的成功；每次现做 Response，body 只能读一次。
const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
  const method = String(init?.method ?? 'GET').toUpperCase()
  const key = `${method} ${new URL(String(input), 'http://localhost').pathname}`
  return replies.get(key)?.() ?? json({ success: true, data: {} })
})

const cleanup: Array<() => void> = []
const toast = useToast()

type ConfigStore = ReturnType<typeof useConfigStore>
type Panels = Partial<Record<ServiceId, (store: ConfigStore) => VNodeChild>>

// 模拟 ConfigPage：一次只挂当前服务的面板（切走就卸载），下面是保存条。
async function mountPage(panels: Panels, values: Record<string, unknown>, active: ServiceId) {
  const pinia = createPinia()
  const Page = defineComponent({
    setup() {
      const store = useConfigStore()
      return () =>
        h('div', [
          h('section', { key: store.activeService }, [
            panels[store.activeService]?.(store) ?? null,
          ]),
          h(DirtyDock),
        ])
    },
  })
  const wrapper: VueWrapper = mount(Page, {
    attachTo: document.body,
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  for (const [key, value] of Object.entries(values)) {
    store.original[key] = value
    store.current[key] = Array.isArray(value) ? value.slice() : value
  }
  store.setActiveService(active)
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper, store }
}

const saveButton = (wrapper: VueWrapper) => wrapper.get('#dirtyDock [data-action="save-config"]')
const issueButton = (wrapper: VueWrapper) => wrapper.find('[data-action="reveal-field-issue"]')

const ttlField = () =>
  h(FieldTune, {
    id: 'forward_rex_session_ttl_days',
    label: 'Rex 会话有效期',
    min: 1,
    max: 365,
    integer: true,
    strict: true,
  })
const embyField = () => h(FieldInput, { id: 'settings_emby_base_url', label: 'Emby 地址' })
// 和 HdhivePanel 一样：面板把 Cron 的校验函数交给 FieldInput
const cronField = () =>
  h(FieldInput, {
    id: 'hdhive_checkin_cron',
    label: 'Cron 表达式',
    validate: (value: unknown) => cronError(String(value ?? '')),
  })

beforeEach(() => {
  localStorage.clear()
  replies.clear()
  toast.items.splice(0)
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  toast.items.splice(0)
  vi.unstubAllGlobals()
})

describe('保存条：改过的字段还有错时不能保存', () => {
  it('数值越界：「保存」禁用并写明哪一项，改对后恢复', async () => {
    const { wrapper } = await mountPage(
      { forward: ttlField },
      { forward_rex_session_ttl_days: 30 },
      'forward',
    )
    await wrapper.get('#forward_rex_session_ttl_days').setValue('400')

    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
    expect(issueButton(wrapper).text()).toContain('1 项要先改才能保存')
    expect(issueButton(wrapper).text()).toContain(
      '「Forward / Rex 订阅桥」里的「Rex 会话有效期」：不能大于 365，保存会失败',
    )

    await wrapper.get('#forward_rex_session_ttl_days').setValue('90')

    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()
    expect(issueButton(wrapper).exists()).toBe(false)
  })

  it('切到别的面板（字段已卸载）也不能保存；点提示切回去并聚焦那个字段', async () => {
    const { wrapper, store } = await mountPage(
      { forward: ttlField, emby: embyField },
      { forward_rex_session_ttl_days: 30, settings_emby_base_url: '' },
      'forward',
    )
    await wrapper.get('#forward_rex_session_ttl_days').setValue('400')
    store.setActiveService('emby')
    await nextTick()
    expect(wrapper.find('#forward_rex_session_ttl_days').exists()).toBe(false)

    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
    await issueButton(wrapper).trigger('click')
    await flushPromises()

    expect(store.activeService).toBe('forward')
    expect(document.activeElement?.id).toBe('forward_rex_session_ttl_days')
  })

  it('没改过的字段有错不拦保存（后端只校验提交的字段）', async () => {
    const { wrapper } = await mountPage(
      { forward: () => [ttlField(), embyField()] },
      { forward_rex_session_ttl_days: 400, settings_emby_base_url: '' },
      'forward',
    )
    await wrapper.get('#settings_emby_base_url').setValue('http://emby.local:8096')

    expect(wrapper.text()).toContain('不能大于 365，保存会失败')
    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()
    expect(issueButton(wrapper).exists()).toBe(false)
  })

  it('从「查看变更」打开的预览里，「应用全部」同样不能点，并列出要改的项', async () => {
    const { wrapper } = await mountPage(
      { forward: ttlField },
      { forward_rex_session_ttl_days: 30 },
      'forward',
    )
    await wrapper.get('#forward_rex_session_ttl_days').setValue('400')
    await wrapper.get('#dirtyDock [data-action="open-diff"]').trigger('click')
    await nextTick()

    expect(wrapper.get('#btnDiffApply').attributes('disabled')).toBeDefined()
    expect(wrapper.get('.diff-blocked').text()).toContain('1 项要先改才能保存')
    expect(wrapper.get('.diff-blocked').text()).toContain(
      '「Forward / Rex 订阅桥」里的「Rex 会话有效期」：不能大于 365，保存会失败',
    )
  })

  it('后端拒绝某个字段：提示换成页面上的叫法，切到那个面板并聚焦该字段', async () => {
    const { wrapper, store } = await mountPage(
      { hdhive: cronField, emby: embyField },
      { hdhive_checkin_cron: '5 9 * * *', settings_emby_base_url: '' },
      'hdhive',
    )
    // 段数对、取值越界：前端只查段数，要靠后端拒绝
    await wrapper.get('#hdhive_checkin_cron').setValue('99 9 * * *')
    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()
    store.setActiveService('emby')
    await nextTick()
    replies.set(SAVE, () =>
      json({
        success: false,
        data: null,
        error: { code: 'HTTP_ERROR', message: 'invalid config value: hdhive.checkin_cron' },
      }),
    )

    await saveButton(wrapper).trigger('click')
    await nextTick()
    await wrapper.get('#btnDiffApply').trigger('click')
    await flushPromises()

    expect(toast.items.map((t) => [t.type, t.message])).toEqual([
      ['error', '保存失败：「HDHive」里的「Cron 表达式」值无效'],
    ])
    expect(store.activeService).toBe('hdhive')
    expect(document.activeElement?.id).toBe('hdhive_checkin_cron')
    expect(store.isDirty).toBe(true)
  })

  it('后端拒绝的字段就在当前面板：弹窗把焦点还给「保存」之后，再聚焦到字段', async () => {
    const { wrapper } = await mountPage(
      { hdhive: cronField },
      { hdhive_checkin_cron: '5 9 * * *' },
      'hdhive',
    )
    await wrapper.get('#hdhive_checkin_cron').setValue('99 9 * * *')
    replies.set(SAVE, () =>
      json({
        success: false,
        data: null,
        error: { code: 'HTTP_ERROR', message: 'invalid config value: hdhive.checkin_cron' },
      }),
    )

    // 浏览器里点按钮会聚焦它；弹窗打开时记下它，关闭时还给它
    ;(saveButton(wrapper).element as HTMLButtonElement).focus()
    await saveButton(wrapper).trigger('click')
    await nextTick()
    await wrapper.get('#btnDiffApply').trigger('click')
    await flushPromises()

    expect(document.activeElement?.id).toBe('hdhive_checkin_cron')
  })

  it('Cron 段数不对：前端就拦下，不用等后端', async () => {
    const { wrapper } = await mountPage(
      { hdhive: cronField },
      { hdhive_checkin_cron: '5 9 * * *' },
      'hdhive',
    )
    await wrapper.get('#hdhive_checkin_cron').setValue('5 9 * *')

    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
    expect(issueButton(wrapper).text()).toContain(
      '「HDHive」里的「Cron 表达式」：需要 5 段（分 时 日 月 周），现在是 4 段',
    )
  })
})

describe('列表字段：按后端的处理方式决定拦不拦保存', () => {
  async function addTags(wrapper: VueWrapper, id: string, text: string) {
    const input = wrapper.get(`#${id}__input`)
    await input.setValue(text)
    await input.trigger('keydown', { key: 'Enter' })
  }

  it('Webhook 来源 IP 有一项不对，后端整次拒绝：拦下保存', async () => {
    const { wrapper, store } = await mountPage(
      { webhook: () => h(WebhookPanel) },
      {
        settings_webhook_secret: '',
        settings_webhook_allowed_ips: [],
        settings_webhook_trust_proxy: false,
        settings_webhook_trusted_proxy_ips: [],
      },
      'webhook',
    )
    await addTags(wrapper, 'settings_webhook_allowed_ips', '10.0.0.1 10.0.0.300')

    expect(store.current.settings_webhook_allowed_ips).toEqual(['10.0.0.1', '10.0.0.300'])
    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
    expect(issueButton(wrapper).text()).toContain(
      '「Webhook」里的「允许的来源 IP」：1 项格式不正确',
    )
  })

  it('Telegram 用户白名单里不是整数的项保存时被丢弃：只就地提示，不拦保存', async () => {
    const { wrapper, store } = await mountPage(
      { telegram: () => h(TelegramPanel) },
      { telegram_allowed_user_ids: [], telegram_allowed_chat_ids: [] },
      'telegram',
    )
    await addTags(wrapper, 'telegram_allowed_user_ids', '12345 abc')

    expect(wrapper.text()).toContain('1 项格式不正确')
    expect(store.isDirty).toBe(true)
    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()
    expect(store.fieldIssues).toEqual([])
  })

  it('Telegram 群组白名单只有全部无效时整次被拒绝：那时才拦', async () => {
    const { wrapper, store } = await mountPage(
      { telegram: () => h(TelegramPanel) },
      { telegram_allowed_user_ids: [], telegram_allowed_chat_ids: [] },
      'telegram',
    )
    await addTags(wrapper, 'telegram_allowed_chat_ids', '-1001234567890 abc')
    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()

    await wrapper.get('[aria-label="删除 -1001234567890"]').trigger('click')

    expect(store.current.telegram_allowed_chat_ids).toEqual(['abc'])
    expect(saveButton(wrapper).attributes('disabled')).toBeDefined()
    expect(issueButton(wrapper).text()).toContain(
      '「Telegram Bot」里的「群组 / 频道回调白名单」：没有一项格式正确',
    )
  })
})

describe('列表字段：和后端 int() 一样解析', () => {
  it('+123、1_000、全角数字都算有效，存成数字，同一个数不重复', async () => {
    const { wrapper, store } = await mountPage(
      { telegram: () => h(TelegramPanel) },
      { telegram_allowed_user_ids: [], telegram_allowed_chat_ids: [] },
      'telegram',
    )
    const input = wrapper.get('#telegram_allowed_user_ids__input')
    await input.setValue('+123 1_000 １２３')
    await input.trigger('keydown', { key: 'Enter' })

    expect(store.current.telegram_allowed_user_ids).toEqual([123, 1000])
    expect(wrapper.text()).not.toContain('格式不正确')
  })
})

// 改坏之后被别的选项藏起来的字段：照样拦保存（后端也会拒绝），但要能就地恢复，不用先切回原来的设置
describe('改坏的字段被藏起来了', () => {
  const hideableTtl = (store: ConfigStore) => (store.current.forward_debug ? null : ttlField())
  const VALUES = { forward_rex_session_ttl_days: 30, forward_debug: false }

  async function breakThenHide() {
    const page = await mountPage({ forward: hideableTtl }, VALUES, 'forward')
    await page.wrapper.get('#forward_rex_session_ttl_days').setValue('400')
    page.store.setField('forward_debug', true)
    await nextTick()
    expect(page.wrapper.find('#forward_rex_session_ttl_days').exists()).toBe(false)
    return page
  }

  it('保存条上的提示能「恢复原值」：只撤这一项，别的改动还在，恢复后能保存', async () => {
    const { wrapper, store } = await breakThenHide()

    await wrapper.get('#dirtyDock [data-action="revert-field-issue"]').trigger('click')
    await nextTick()

    expect(store.current.forward_rex_session_ttl_days).toBe(30)
    expect(store.current.forward_debug).toBe(true)
    expect(issueButton(wrapper).exists()).toBe(false)
    expect(saveButton(wrapper).attributes('disabled')).toBeUndefined()
  })

  it('点提示时字段不在页面上：说明被别的选项藏起来了，并指出可以恢复原值', async () => {
    const { wrapper } = await breakThenHide()

    await issueButton(wrapper).trigger('click')
    await flushPromises()

    const messages = toast.items.map((t) => t.message)
    expect(messages).toHaveLength(1)
    expect(messages[0]).toContain('隐藏')
    expect(messages[0]).toContain('恢复原值')
  })

  it('「查看变更」预览里的待改项也能逐项恢复原值', async () => {
    const { wrapper, store } = await breakThenHide()
    await wrapper.get('#dirtyDock [data-action="open-diff"]').trigger('click')
    await nextTick()

    await wrapper.get('.diff-blocked [data-action="revert-field-issue"]').trigger('click')
    await nextTick()

    expect(store.current.forward_rex_session_ttl_days).toBe(30)
    expect(wrapper.find('.diff-blocked').exists()).toBe(false)
    expect(wrapper.get('#btnDiffApply').attributes('disabled')).toBeUndefined()
  })
})
