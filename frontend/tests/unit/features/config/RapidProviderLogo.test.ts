import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RapidProviderLogo from '@/features/config/components/RapidProviderLogo.vue'

describe('RapidProviderLogo', () => {
  it('已知来源渲染打包的官方图标（装饰性：alt 为空，整体 aria-hidden）', () => {
    const wrapper = mount(RapidProviderLogo, { props: { providerId: 'baidu', label: '百度' } })
    const img = wrapper.get('img')
    expect(img.attributes('src')).toContain('baidu')
    expect(img.attributes('alt')).toBe('')
    expect(wrapper.attributes('aria-hidden')).toBe('true')
    expect(wrapper.text()).toBe('')
  })

  it('图标加载失败或未知来源时回退到字形', async () => {
    const wrapper = mount(RapidProviderLogo, { props: { providerId: 'quark', label: '夸克' } })
    await wrapper.get('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text()).toBe('夸')

    const unknown = mount(RapidProviderLogo, {
      props: { providerId: 'future_pan', label: '未来网盘' },
    })
    expect(unknown.find('img').exists()).toBe(false)
    expect(unknown.text()).toBe('未')
  })

  it('未配置（muted）时加降饱和样式类', () => {
    const wrapper = mount(RapidProviderLogo, {
      props: { providerId: 'uc', label: 'UC', muted: true },
    })
    expect(wrapper.classes()).toContain('is-muted')
  })
})
