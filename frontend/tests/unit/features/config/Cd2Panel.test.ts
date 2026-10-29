// CD2 面板：测试结果判定、提交给测试接口的字段、gRPC 模式的结论措辞。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import Cd2Panel from '@/features/config/components/panels/Cd2Panel.vue'

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []

const SAVED = {
  crawler_cd2_enabled: true,
  crawler_cd2_mode: 'cloudapi',
  crawler_cd2_base_url: 'http://cd2.local:19798',
  crawler_cd2_grpc_addr: '',
  crawler_cd2_save_path: '/downloads',
  crawler_cd2_username: 'carol',
  crawler_cd2_password: 'ab****yz',
  crawler_cd2_token: '',
  crawler_cd2_auto_mkdir: true,
  crawler_cd2_cloud_name: '',
  crawler_cd2_cloud_account_id: '',
  crawler_cd2_webhook_secret: '',
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
}

async function mountPanel(values: Record<string, unknown> = {}) {
  const pinia = createPinia()
  const wrapper = mount(Cd2Panel, {
    global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  const store = useConfigStore(pinia)
  Object.assign(store.original, SAVED, values)
  Object.assign(store.current, SAVED, values)
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper: wrapper as VueWrapper, store }
}

function testButton(wrapper: VueWrapper) {
  const btn = wrapper.findAll('button').find((b) => /测试连接|测试登录|检查配置/.test(b.text()))
  if (!btn) throw new Error('test button not found')
  return btn
}

function testRequestBody(): Record<string, unknown> {
  const call = fetchMock.mock.calls.find(([url]) => String(url).includes('/settings/test-cd2'))
  if (!call) throw new Error('test-cd2 was not requested')
  return JSON.parse(String(call[1]?.body ?? '{}'))
}

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  vi.unstubAllGlobals()
})

describe('Cd2Panel test action', () => {
  it('treats a resolved test response as success (backend returns {status:"OK"}, no ok field)', async () => {
    fetchMock.mockResolvedValue(
      json({
        success: true,
        data: { status: 'OK', message: '✅ CD2 可用：已连接并读取目录 /downloads' },
      }),
    )
    const { wrapper, store } = await mountPanel()

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(store.services.cd2.status).toBe('ok')
  })

  it('submits the form username, but not the masked saved password', async () => {
    fetchMock.mockResolvedValue(json({ success: true, data: { status: 'OK' } }))
    const { wrapper } = await mountPanel({ crawler_cd2_username: 'dave' })

    await testButton(wrapper).trigger('click')
    await flushPromises()

    const body = testRequestBody()
    expect(body).toMatchObject({
      mode: 'cloudapi',
      base_url: 'http://cd2.local:19798',
      username: 'dave',
    })
    expect(body).not.toHaveProperty('password')
  })

  it('submits a newly typed password so the test reflects the form', async () => {
    fetchMock.mockResolvedValue(json({ success: true, data: { status: 'OK' } }))
    const { wrapper, store } = await mountPanel()
    store.setField('crawler_cd2_password', 'fresh-password')

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(testRequestBody()).toMatchObject({ password: 'fresh-password' })
  })

  it('in gRPC mode a passing test means CD2 really answered, shown as ok', async () => {
    // 后端 gRPC 测试会带 Token 真正读一次目录（GetSubFiles），通过即连通。
    fetchMock.mockResolvedValue(
      json({
        success: true,
        data: { status: 'OK', message: '✅ CD2 可用：已连接并读取目录 /downloads' },
      }),
    )
    const { wrapper, store } = await mountPanel({
      crawler_cd2_mode: 'grpc',
      crawler_cd2_token: 'to****en',
    })

    const btn = testButton(wrapper)
    expect(btn.text()).toContain('测试连接')
    expect(btn.attributes('title')).not.toContain('没有真正连接')
    await btn.trigger('click')
    await flushPromises()

    expect(store.services.cd2.status).toBe('ok')
    expect(wrapper.text()).toContain('连接成功')
    expect(wrapper.text()).not.toContain('没有真正连接')
    expect(wrapper.text()).not.toContain('只看填没填')
    expect(testRequestBody()).not.toHaveProperty('token')
  })

  it('keeps the backend failure reason when the test fails', async () => {
    fetchMock.mockResolvedValue(
      json({
        success: false,
        error: { code: 'CD2_INVALID', message: 'CD2 CloudAPI 模式需要用户名/密码' },
      }),
    )
    const { wrapper, store } = await mountPanel()

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(store.services.cd2.status).toBe('err')
    expect(store.services.cd2.message).toContain('需要用户名/密码')
  })
})

describe('Cd2Panel copy matches backend behaviour', () => {
  it('says callbacks are rejected (403) while no secret is set, and polling still runs', async () => {
    const { wrapper } = await mountPanel()

    const secret = wrapper.find('input#crawler_cd2_webhook_secret')
    expect(secret.attributes('placeholder')).toBe('未设置时拒绝所有回调')
    expect(wrapper.text()).toContain('这个接口会拒绝所有回调（返回 403）')
    expect(wrapper.text()).toContain('任务状态仍由后台轮询更新')
    expect(wrapper.text()).not.toContain('任何能访问这个接口的人都能伪造任务状态')
    expect(wrapper.text()).toContain('CD2 自己不会调用这个接口')
  })

  it('drops the no-secret note once a secret is saved', async () => {
    const { wrapper } = await mountPanel({ crawler_cd2_webhook_secret: 'se****et' })

    expect(wrapper.text()).not.toContain('拒绝所有回调（返回 403）')
  })

  it('explains the save path normalisation, including repeated slashes', async () => {
    const { wrapper } = await mountPanel({ crawler_cd2_save_path: '' })

    expect(wrapper.text()).toContain('会自动补上开头的 /、合并连续的 /、去掉末尾的 /。')
  })

  it('shows the folder trail with repeated slashes collapsed', async () => {
    const { wrapper } = await mountPanel({ crawler_cd2_save_path: '115//NSFW/' })

    const crumbs = wrapper.findAll('.cd2-crumb').map((c) => c.text())
    expect(crumbs).toEqual(['115', 'NSFW'])
  })

  it('describes cloud name / account id as the whole-account fallback lookup', async () => {
    const { wrapper } = await mountPanel()

    expect(wrapper.text()).toContain(
      '保存目录的离线列表里找不到任务时，用这两项翻整个网盘账号的离线列表。和提交无关。',
    )
  })
})
