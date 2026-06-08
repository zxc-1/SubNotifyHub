import { mount } from '@vue/test-utils'
import { describe, it, expect, beforeEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import SkinToggle from '@/components/SkinToggle.vue'
import { useAppStore } from '@/stores/app'

// 登录/改密页(blank 布局,无 TopBar)的可见皮肤开关入口。
describe('SkinToggle', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
  })

  it('renders a button reflecting current skin', () => {
    const wrapper = mount(SkinToggle, { attachTo: document.body })
    const btn = wrapper.find('button')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('aria-pressed')).toBe('false')
    wrapper.unmount()
  })

  it('toggles skin on click and reflects pressed state', async () => {
    const store = useAppStore()
    const wrapper = mount(SkinToggle, { attachTo: document.body })
    expect(store.skin).toBe('classic')
    await wrapper.find('button').trigger('click')
    expect(store.skin).toBe('spark')
    expect(wrapper.find('button').attributes('aria-pressed')).toBe('true')
    await wrapper.find('button').trigger('click')
    expect(store.skin).toBe('classic')
    wrapper.unmount()
  })

  // ⑥ 统一图标语言:复用 SkinIcon 两态符号,且图标随当前皮肤切换形态(反映状态)
  it('shows a two-state icon (SkinIcon) reflecting the current skin', async () => {
    const store = useAppStore()
    const wrapper = mount(SkinToggle, { attachTo: document.body })
    expect(wrapper.find('[data-skin-variant="classic"]').exists()).toBe(true)
    await wrapper.find('button').trigger('click')
    expect(store.skin).toBe('spark')
    expect(wrapper.find('[data-skin-variant="spark"]').exists()).toBe(true)
    wrapper.unmount()
  })

  // ⑦ bar 变体:嵌入顶栏 flex 流(非浮层),避免压住 bar 内其它元素
  it('renders an inline (non-floating) bar variant when variant=bar', () => {
    const wrapper = mount(SkinToggle, { props: { variant: 'bar' }, attachTo: document.body })
    expect(wrapper.find('button').classes()).toContain('skin-fab--bar')
    wrapper.unmount()
  })

  it('defaults to the floating fab variant', () => {
    const wrapper = mount(SkinToggle, { attachTo: document.body })
    expect(wrapper.find('button').classes()).not.toContain('skin-fab--bar')
    wrapper.unmount()
  })
})
