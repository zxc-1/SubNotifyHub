// 各服务面板的「测试」按钮：离开配置页时 main.ts 的路由守卫会 abortInflight，测试请求被取消。
// 取消不是服务的结论：放回测试前的状态，不记成失败、不弹提示（提示是全局的，会跟到别的页面）。
// MediaHelp 的同一组用例在 ForwardPanel.test.ts。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import type { Component } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import type { ServiceId } from '@/features/config/api'
import { useConfigStore } from '@/features/config/store'
import Cd2Panel from '@/features/config/components/panels/Cd2Panel.vue'
import Cloud115Panel from '@/features/config/components/panels/Cloud115Panel.vue'
import EmbyPanel from '@/features/config/components/panels/EmbyPanel.vue'
import NotifierPanel from '@/features/config/components/panels/NotifierPanel.vue'
import TelegramPanel from '@/features/config/components/panels/TelegramPanel.vue'
import TmdbPanel from '@/features/config/components/panels/TmdbPanel.vue'

const STATUS_KEY = 'subnotifyhub:config-service-status:v1'

interface PanelCase {
  name: string
  panel: Component
  id: ServiceId
  button: RegExp
  // 点测试前要填好的字段（有的面板没填就不发请求）
  values: Record<string, unknown>
}

const CASES: PanelCase[] = [
  {
    name: 'Emby',
    panel: EmbyPanel,
    id: 'emby',
    button: /^测试连接$/,
    values: { settings_emby_base_url: 'http://emby.local:8096', settings_emby_api_key: 'ab****yz' },
  },
  {
    name: 'TMDB',
    panel: TmdbPanel,
    id: 'tmdb',
    button: /^测试 Key$/,
    values: { settings_tmdb_api_key: 'ab****yz' },
  },
  { name: '通知器', panel: NotifierPanel, id: 'notifier', button: /^自检$/, values: {} },
  {
    name: 'Telegram',
    panel: TelegramPanel,
    id: 'telegram',
    button: /^验证 Token$/,
    values: { telegram_bot_token: '123456:ABCdef-ghi' },
  },
  {
    name: 'CloudDrive2',
    panel: Cd2Panel,
    id: 'cd2',
    button: /^测试登录$/,
    values: {
      crawler_cd2_mode: 'cloudapi',
      crawler_cd2_base_url: 'http://cd2.local:19798',
      crawler_cd2_username: 'carol',
    },
  },
  {
    name: '115 云盘',
    panel: Cloud115Panel,
    id: 'cloud115',
    button: /^检查 Cookie$/,
    values: { cloud115_cookie: 'UID=1****cd', cloud115_qr_app: 'web' },
  },
]

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []
// 点了测试之后发出的请求一直挂着，直到被取消；挂载时的请求照常回空数据
let stallFromNowOn = false

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
}

function respond(_input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  if (!stallFromNowOn) return Promise.resolve(json({ success: true, data: {} }))
  return new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
  })
}

async function mountPanel(c: PanelCase) {
  const pinia = createPinia()
  const client = new ApiClient()
  const wrapper = mount(c.panel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: client },
      stubs: { teleport: true },
    },
  }) as VueWrapper
  const store = useConfigStore(pinia)
  Object.assign(store.original, c.values)
  Object.assign(store.current, c.values)
  await flushPromises()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper, store, client }
}

function testButton(wrapper: VueWrapper, label: RegExp) {
  const button = wrapper.findAll('button').find((b) => label.test(b.text().trim()))
  if (!button) throw new Error(`没找到测试按钮 ${label}`)
  return button
}

function toasts() {
  return useToast().items.map(({ type, message }) => ({ type, message }))
}

beforeEach(() => {
  localStorage.clear()
  useToast().items.splice(0)
  stallFromNowOn = false
  fetchMock.mockReset()
  fetchMock.mockImplementation(respond)
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  useToast().items.splice(0)
  useConfirm().answer(false)
  vi.unstubAllGlobals()
})

// %s 插入的名字不带引号（$name 会给字符串加引号），这样 -t 可以按「Emby 面板」筛选
describe.each(CASES.map((c) => [c.name, c] as const))('%s 面板：测试被离开页面取消', (_name, c) => {
  it.each([
    ['上次成功', { status: 'ok', latency_ms: 42, message: '上次的结果', ts: 1, source: 'manual' }],
    ['上次失败', { status: 'err', message: '上次没连上', ts: 1, source: 'manual' }],
  ])('%s：放回测试前的结果，不记成失败、不弹提示', async (_label, earlier) => {
    localStorage.setItem(STATUS_KEY, JSON.stringify({ [c.id]: earlier }))
    const { wrapper, store, client } = await mountPanel(c)
    expect(store.services[c.id]).toEqual(earlier)

    stallFromNowOn = true
    await testButton(wrapper, c.button).trigger('click')
    await flushPromises()
    expect(store.services[c.id].status).toBe('loading')
    expect(fetchMock).toHaveBeenCalled()

    client.abortInflight('route-change')
    await flushPromises()

    expect(store.services[c.id]).toEqual(earlier)
    expect(toasts()).toEqual([])
    expect(JSON.parse(localStorage.getItem(STATUS_KEY) ?? '{}')[c.id]).toEqual(earlier)
  })
})
