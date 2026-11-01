import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import RapidSourceQrLogin from '@/features/config/components/RapidSourceQrLogin.vue'

const state = vi.hoisted(() => ({
  options: null as null | { onAuthorized: () => void },
  start: vi.fn(),
  stop: vi.fn(),
}))
const status = ref('starting')
const message = ref<string | null>(null)
const qrImage = ref('')
const secondsLeft = ref(0)
vi.mock('@/features/config/useSourceLogin', () => ({
  useSourceLogin: (options: { onAuthorized: () => void }) => {
    state.options = options
    return {
      status,
      message,
      qrImage,
      secondsLeft,
      start: state.start,
      stop: state.stop,
      dispose: state.stop,
    }
  },
}))

function mountQr() {
  return mount(RapidSourceQrLogin, {
    props: { providerId: 'aliyun', name: '阿里云盘', label: '阿里云盘 App 扫码' },
  })
}

beforeEach(() => {
  state.start.mockReset()
  state.stop.mockReset()
  status.value = 'starting'
  message.value = null
  qrImage.value = ''
  secondsLeft.value = 0
})

describe('RapidSourceQrLogin', () => {
  it('挂载即取码，卸载时停止并取消会话', () => {
    const wrapper = mountQr()
    expect(state.start).toHaveBeenCalledWith('aliyun', 'qr')
    expect(wrapper.find('.rapid-qr-skeleton').exists()).toBe(true)
    wrapper.unmount()
    expect(state.stop).toHaveBeenCalled()
  })

  it('等待扫码：显示二维码、倒计时与扫码步骤', async () => {
    const wrapper = mountQr()
    status.value = 'pending'
    qrImage.value = 'data:image/svg+xml;base64,AAA'
    secondsLeft.value = 95
    await wrapper.vm.$nextTick()
    expect(wrapper.get('img.rapid-qr-image').attributes('src')).toBe(
      'data:image/svg+xml;base64,AAA',
    )
    expect(wrapper.get('img.rapid-qr-image').attributes('alt')).toBe('阿里云盘 登录二维码')
    expect(wrapper.text()).toContain('1:35')
    expect(wrapper.text()).toContain('阿里云盘 App')
    expect(wrapper.find('.rapid-qr-overlay').exists()).toBe(false)
  })

  it('已扫码与过期给出覆盖层；过期/失败可重新获取', async () => {
    const wrapper = mountQr()
    qrImage.value = 'data:x'
    status.value = 'scanned'
    message.value = '已扫码，请在手机上确认'
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.rapid-qr-overlay').text()).toContain('已扫码')
    expect(wrapper.get('[role="status"]').text()).toContain('请在手机上确认')

    status.value = 'expired'
    message.value = '二维码已过期，请重新获取'
    await wrapper.vm.$nextTick()
    await wrapper.get('button[data-action="qr-refresh"]').trigger('click')
    expect(state.start).toHaveBeenLastCalledWith('aliyun', 'qr')

    status.value = 'failed'
    message.value = '获取二维码失败，请稍后重试'
    await wrapper.vm.$nextTick()
    expect(wrapper.get('[role="alert"]').text()).toContain('获取二维码失败')
    expect(wrapper.find('button[data-action="qr-refresh"]').exists()).toBe(true)
  })

  it('授权成功时向上发出 authorized', () => {
    const wrapper = mountQr()
    state.options?.onAuthorized()
    expect(wrapper.emitted('authorized')).toHaveLength(1)
  })
})
