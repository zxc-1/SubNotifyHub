import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import Button from '@/components/Button.vue'

describe('Button', () => {
  it('renders slot content', () => {
    const wrapper = mount(Button, { slots: { default: '保存' } })
    expect(wrapper.text()).toContain('保存')
  })

  it('disables the button while loading', () => {
    const wrapper = mount(Button, { props: { loading: true }, slots: { default: '保存' } })
    expect(wrapper.find('button').attributes('disabled')).toBeDefined()
  })

  it('shows a spinner element when loading', () => {
    const wrapper = mount(Button, { props: { loading: true }, slots: { default: '保存' } })
    // loading 必须有可见的加载指示元素，而不只是变灰
    expect(wrapper.find('.btn-spinner').exists()).toBe(true)
  })

  it('shows no spinner when not loading', () => {
    const wrapper = mount(Button, { props: { loading: false }, slots: { default: '保存' } })
    expect(wrapper.find('.btn-spinner').exists()).toBe(false)
  })

  it('marks the button busy for assistive tech while loading', () => {
    const wrapper = mount(Button, { props: { loading: true }, slots: { default: '保存' } })
    expect(wrapper.find('button').attributes('aria-busy')).toBe('true')
  })
})
