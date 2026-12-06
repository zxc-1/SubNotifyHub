// 集成总线的原生卡片：外壳（标题、读取中、读取失败）、开关的 v-model 用法、只在原生后端可用时显示。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h } from 'vue'
import { ApiClient } from '@/api/client'
import { ApiError } from '@/api/errors'
import { API_KEY } from '@/composables/useApi'
import FieldSwitch from '@/features/config/components/FieldSwitch.vue'
import NativeCard from '@/features/config/components/native/NativeCard.vue'
import { useNativeGate } from '@/features/config/components/native/useNativeGate'
import { useConfigStore } from '@/features/config/store'
import { makeCapabilities } from '../../../fixtures/media/jobs'

const fetchMock = vi.fn<typeof fetch>()

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

describe('NativeCard', () => {
  it('写明是原生媒体后端的设置，有标题、说明、徽标和动作区', () => {
    const w = mount(NativeCard, {
      props: {
        title: 'Emby 回调',
        desc: '原生后端怎么处理 Emby 的推送',
        badge: '已接管',
        badgeTone: 'ok',
      },
      slots: { default: '<p class="body">正文</p>', actions: '<button class="act">核对</button>' },
    })
    expect(w.get('.cfg-eyebrow').text()).toBe('原生媒体后端')
    expect(w.get('h3').text()).toBe('Emby 回调')
    expect(w.get('.native-card-desc').text()).toBe('原生后端怎么处理 Emby 的推送')
    expect(w.get('.cfg-badge').text()).toBe('已接管')
    expect(w.get('.cfg-badge').attributes('data-tone')).toBe('ok')
    expect(w.find('.act').exists()).toBe(true)
    expect(w.find('.body').exists()).toBe(true)
  })

  it('读取中只显示读取中；读取失败显示原因，「重新读取」通知外面', async () => {
    const loading = mount(NativeCard, {
      props: { title: 'Emby 回调', loading: true },
      slots: { default: '<p class="body">正文</p>' },
    })
    expect(loading.text()).toContain('正在读取')
    expect(loading.find('.body').exists()).toBe(false)

    const err = new ApiError('还没配置 Emby 地址和 API Key', 409, 'EMBY_UNCONFIGURED')
    const failed = mount(NativeCard, {
      props: { title: 'Emby 回调', error: err },
      slots: { default: '<p class="body">正文</p>' },
    })
    expect(failed.find('.body').exists()).toBe(false)
    expect(failed.get('[role="alert"]').text()).toContain('还没配置 Emby 地址和 API Key')
    await failed.get('[data-action="reload"]').trigger('click')
    expect(failed.emitted('retry')).toHaveLength(1)
  })
})

describe('FieldSwitch 的 v-model 用法', () => {
  it('给了 modelValue 就按它显示，点了只发 update:modelValue，不写配置页的改动', async () => {
    const pinia = createPinia()
    const w = mount(FieldSwitch, {
      props: { id: 'native-emby-enabled', label: '接管 Emby 回调', modelValue: false },
      global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    const store = useConfigStore(pinia)
    expect(w.get('[role="switch"]').attributes('aria-checked')).toBe('false')
    await w.get('[role="switch"]').trigger('click')
    expect(w.emitted('update:modelValue')).toEqual([[true]])
    expect(store.isDirty).toBe(false)
    expect('native-emby-enabled' in store.current).toBe(false)

    await w.setProps({ modelValue: true })
    expect(w.get('[role="switch"]').attributes('aria-checked')).toBe('true')
  })

  it('禁用时点了不发', async () => {
    const w = mount(FieldSwitch, {
      props: { id: 'native-x', label: 'x', modelValue: true, disabled: true },
      global: { plugins: [createPinia()], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    await w.get('[role="switch"]').trigger('click')
    expect(w.emitted('update:modelValue')).toBeUndefined()
  })
})

describe('useNativeGate', () => {
  const Probe = defineComponent({
    setup() {
      const native = useNativeGate()
      return () => h('p', native.value ? 'native' : 'legacy')
    },
  })

  function mountProbe() {
    return mount(Probe, {
      global: { plugins: [createPinia()], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
  }

  it('后端没有原生接口（404）时不显示原生卡片', async () => {
    fetchMock.mockResolvedValue(
      json({ success: false, error: { code: 'NOT_FOUND', message: 'Not Found' } }, 404),
    )
    const w = mountProbe()
    await flushPromises()
    expect(String(fetchMock.mock.calls[0][0])).toContain('/api/media/capabilities')
    expect(w.text()).toBe('legacy')
  })

  it('原生后端关着（enabled=false）时也不显示', async () => {
    fetchMock.mockResolvedValue(json({ success: true, data: makeCapabilities({ enabled: false }) }))
    const w = mountProbe()
    await flushPromises()
    expect(w.text()).toBe('legacy')
  })

  it('原生后端可用时显示；能力表还没读回来时先按不可用（不闪出原生卡片）', async () => {
    let answer: (r: Response) => void = () => {}
    fetchMock.mockReturnValue(new Promise<Response>((resolve) => (answer = resolve)))
    const w = mountProbe()
    await flushPromises()
    expect(w.text()).toBe('legacy')
    answer(json({ success: true, data: makeCapabilities() }))
    await flushPromises()
    expect(w.text()).toBe('native')
  })
})
