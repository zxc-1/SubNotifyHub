import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'

const capabilityGet = vi.fn()

vi.mock('@/features/rapid/api', () => ({
  useRapidApi: () => ({ capabilities: { get: capabilityGet } }),
}))

beforeEach(() => {
  capabilityGet.mockReset()
  capabilityGet.mockResolvedValue({ mode: 'legacy_create_probe', checked_at: '', providers: [] })
})

describe('RapidCapabilityStatus', () => {
  it('挂载时读取缓存 capability 并展示 provider 状态', async () => {
    capabilityGet.mockResolvedValue({
      mode: 'discovered',
      checked_at: '2026-07-12T00:00:00Z',
      providers: [
        { provider: 'quark_share', label: '夸克', status: 'ready', message: null },
        { provider: 'uc_share', label: 'UC', status: 'not_configured', message: null },
      ],
    })

    const wrapper = mount(RapidCapabilityStatus)
    await flushPromises()

    expect(capabilityGet).toHaveBeenCalledWith(false, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('夸克')
    expect(wrapper.text()).toContain('可用')
    expect(wrapper.text()).toContain('UC')
    expect(wrapper.text()).toContain('未配置')
  })

  it('刷新按钮强制刷新 capability', async () => {
    const wrapper = mount(RapidCapabilityStatus)
    await flushPromises()

    await wrapper.get('[aria-label="刷新 OpenList 能力"]').trigger('click')
    await flushPromises()

    expect(capabilityGet).toHaveBeenLastCalledWith(true, expect.any(AbortSignal))
  })

  it('请求失败时展示不可达状态且不泄漏后端敏感 message', async () => {
    capabilityGet.mockRejectedValue(new Error('token=secret https://upstream.invalid'))
    const wrapper = mount(RapidCapabilityStatus)
    await flushPromises()

    expect(wrapper.text()).toContain('检测失败')
    expect(wrapper.text()).not.toContain('secret')
    expect(wrapper.text()).not.toContain('upstream.invalid')
  })
})
