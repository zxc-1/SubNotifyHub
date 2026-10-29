// HDHive 面板：手动签到只更新显示，不制造「未保存」；签到结果分类展示。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import HdhivePanel from '@/features/config/components/panels/HdhivePanel.vue'

vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }) }))

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
}

function checkinReply(result: Record<string, unknown>) {
  return json({ success: true, data: { results: [{ username: 'alice', ...result }] } })
}

async function mountPanel() {
  const pinia = createPinia()
  const wrapper = mount(HdhivePanel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  const accounts = [{ username: 'alice', remark: '主号', has_password: true }]
  store.original.hdhive_accounts = accounts
  store.current.hdhive_accounts = accounts.slice()
  store.original.hdhive_checkin_enabled = false
  store.current.hdhive_checkin_enabled = false
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper: wrapper as VueWrapper, store }
}

async function runCheckinForAlice(wrapper: VueWrapper) {
  await wrapper
    .get('[data-action="hdhive-run-checkin-one"][data-username="alice"]')
    .trigger('click')
  await flushPromises()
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

describe('HdhivePanel manual check-in', () => {
  it('shows the result on the card without marking the config as unsaved', async () => {
    fetchMock.mockResolvedValue(
      checkinReply({ ok: true, kind: 'success', message: '签到成功，获得 8 积分', points: 8 }),
    )
    const { wrapper, store } = await mountPanel()

    await runCheckinForAlice(wrapper)

    expect(store.isDirty).toBe(false)
    const card = wrapper.get('.hdhive-acc[data-username="alice"]')
    expect(card.text()).toContain('签到成功')
    expect(card.text()).toContain('8')
  })

  it('keeps an unrelated unsaved edit dirty after a check-in', async () => {
    fetchMock.mockResolvedValue(checkinReply({ ok: true, kind: 'already', message: '今日已签到' }))
    const { wrapper, store } = await mountPanel()
    store.setField('hdhive_checkin_enabled', true)

    await runCheckinForAlice(wrapper)

    expect(store.dirtyKeys).toEqual(['hdhive_checkin_enabled'])
  })

  it('labels challenge_required as needing manual verification', async () => {
    fetchMock.mockResolvedValue(
      checkinReply({
        ok: false,
        kind: 'challenge_required',
        message: 'HDHive 需要完成人机验证',
        description: 'HDHive 已触发安全风控，请完成人机验证或等待风控解除后重试。',
      }),
    )
    const { wrapper } = await mountPanel()

    await runCheckinForAlice(wrapper)

    expect(wrapper.get('.hdhive-acc[data-username="alice"]').text()).toContain('需人工验证')
  })
})

describe('HdhivePanel 全部签到', () => {
  it('按已保存的账号数放宽等待时间', async () => {
    const post = vi.spyOn(ApiClient.prototype, 'post')
    fetchMock.mockImplementation(async () => json({ success: true, data: { results: [] } }))
    const { wrapper, store } = await mountPanel()
    const saved = [
      { username: 'alice', has_password: true },
      { username: 'bob', has_password: true },
    ]
    store.original.hdhive_accounts = saved
    store.current.hdhive_accounts = saved.slice()
    await nextTick()

    await wrapper.get('[data-action="hdhive-run-checkin-all"]').trigger('click')
    await flushPromises()

    // 两个账号：2 × 120 秒 + 账号间隔
    expect(post.mock.calls[0]?.[2]).toEqual(expect.objectContaining({ timeoutMs: 243_000 }))
    post.mockRestore()
  })
})
