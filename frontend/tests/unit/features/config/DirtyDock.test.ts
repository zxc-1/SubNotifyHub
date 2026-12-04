// 底部保存条：保存成功但有项要重启才生效时，提示里写明是哪几项。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useConfigStore } from '@/features/config/store'
import DirtyDock from '@/features/config/components/DirtyDock.vue'

const DiffModalStub = defineComponent({
  emits: ['confirm', 'close'],
  setup(_props, { emit }) {
    return () => h('button', { 'data-test': 'confirm', onClick: () => emit('confirm') })
  },
})

async function mountDock(saveResult: { ok: boolean; detail?: string; restartKeys?: string[] }) {
  const pinia = createPinia()
  const wrapper = mount(DirtyDock, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { DiffModal: DiffModalStub },
    },
  })
  const store = useConfigStore(pinia)
  store.original.hdhive_checkin_enabled = false
  store.current.hdhive_checkin_enabled = true
  vi.spyOn(store, 'saveConfig').mockResolvedValue(saveResult)
  await nextTick()
  return { wrapper, store }
}

describe('DirtyDock 保存结果提示', () => {
  const toast = useToast()

  beforeEach(() => {
    toast.items.splice(0)
  })

  afterEach(() => {
    toast.items.splice(0)
    vi.restoreAllMocks()
  })

  it('有项要重启时用警告提示并列出配置项', async () => {
    const { wrapper, store } = await mountDock({
      ok: true,
      restartKeys: ['HDHIVE_CHECKIN_ENABLED'],
    })

    await wrapper.get('[data-test="confirm"]').trigger('click')
    await flushPromises()

    expect(toast.items).toHaveLength(1)
    expect(toast.items[0]?.type).toBe('warn')
    expect(toast.items[0]?.message).toBe('已保存 1 处变更；重启服务后生效：HDHive 自动签到开关')
    wrapper.unmount()
    store.dispose()
  })

  it('只改了签到调度时不要求重启，写明下一轮排期生效', async () => {
    const { wrapper, store } = await mountDock({ ok: true, restartKeys: ['HDHIVE_CHECKIN_CRON'] })

    await wrapper.get('[data-test="confirm"]').trigger('click')
    await flushPromises()

    expect(toast.items.map((t) => [t.type, t.message])).toEqual([
      ['info', '已保存 1 处变更；从下一轮排期开始生效（重启服务可立即生效）：HDHive 签到 Cron'],
    ])
    wrapper.unmount()
    store.dispose()
  })

  it('都已立即生效时只提示已保存', async () => {
    const { wrapper, store } = await mountDock({ ok: true, restartKeys: [] })

    await wrapper.get('[data-test="confirm"]').trigger('click')
    await flushPromises()

    expect(toast.items.map((t) => [t.type, t.message])).toEqual([['success', '已保存 1 处变更']])
    wrapper.unmount()
    store.dispose()
  })
})

// 离开配置页时 main.ts 的路由守卫会 abortInflight。保存已经发到后端就撤不回了：等它的结果照常提示，
// 不能报成「保存失败」（其实多半已经保存了）。
describe('DirtyDock 保存时离开配置页', () => {
  const toast = useToast()

  beforeEach(() => {
    toast.items.splice(0)
  })

  afterEach(() => {
    toast.items.splice(0)
    vi.unstubAllGlobals()
  })

  it('保存不被取消：后端保存完照常提示「已保存」，表单同步成服务器上的值', async () => {
    const pending: Array<(r: Response) => void> = []
    const fetchMock = vi.fn<typeof fetch>(
      (_input, init) =>
        new Promise<Response>((resolve, reject) => {
          pending.push(resolve)
          init?.signal?.addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          )
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const json = (body: unknown) =>
      new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
    const pinia = createPinia()
    const client = new ApiClient()
    const wrapper = mount(DirtyDock, {
      global: {
        plugins: [pinia],
        provide: { [API_KEY as symbol]: client },
        stubs: { DiffModal: DiffModalStub },
      },
    })
    const store = useConfigStore(pinia)
    store.original.hdhive_checkin_enabled = false
    store.current.hdhive_checkin_enabled = true
    await nextTick()

    await wrapper.get('[data-test="confirm"]').trigger('click')
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain('/admin/api/config/save')
    client.abortInflight('route-change')
    pending[0]?.(json({ success: true, data: { restart_required_keys: [] } }))
    await flushPromises()
    pending[1]?.(json({ success: true, data: { config: { hdhive: { checkin_enabled: true } } } }))
    await flushPromises()

    expect(toast.items.map((t) => [t.type, t.message])).toEqual([['success', '已保存 1 处变更']])
    expect(store.isDirty).toBe(false)
    wrapper.unmount()
    store.dispose()
  })
})
