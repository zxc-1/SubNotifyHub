import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WarpIntro from '@/features/auth/components/WarpIntro.vue'

// SkinToggle 已内嵌入 bar(依赖 pinia);此测试只关心品牌图标,故用替身隔离
vi.mock('@/components/SkinToggle.vue', () => ({
  default: {
    name: 'SkinToggle',
    props: ['variant'],
    template: '<button class="skin-toggle-stub" />',
  },
}))

describe('WarpIntro icon rendering', () => {
  beforeEach(() => {
    vi.spyOn(window, 'requestAnimationFrame').mockReturnValue(1)
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => undefined)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders all brand icons from the public runtime path', () => {
    const wrapper = mount(WarpIntro, {
      props: { tag: '测试入口' },
      slots: { default: '<form aria-label="login-form"></form>' },
      attachTo: document.body,
    })

    const iconSrcs = wrapper.findAll('img[alt="SubNotifyHub"]').map((img) => img.attributes('src'))
    expect(iconSrcs).toEqual([
      '/static/img/icon.png',
      '/static/img/icon.png',
      '/static/img/icon.png',
    ])
  })
})
