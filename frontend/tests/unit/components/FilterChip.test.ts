import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import FilterChip from '@/components/FilterChip.vue'

const options = [
  { value: 'all', label: '全部' },
  { value: 'ok', label: '正常' },
  { value: 'err', label: '失败' },
]

describe('FilterChip', () => {
  it('renders label + current option', () => {
    const wrapper = mount(FilterChip, {
      props: { label: '状态', modelValue: 'ok', options },
    })
    expect(wrapper.text()).toContain('状态')
    expect(wrapper.text()).toContain('正常')
  })

  it('falls back to "全部" for unknown modelValue', () => {
    const wrapper = mount(FilterChip, {
      props: { label: '状态', modelValue: 'unknown', options },
    })
    expect(wrapper.text()).toContain('全部')
  })

  it('opens popover on click and lists options', async () => {
    const wrapper = mount(FilterChip, {
      props: { label: '状态', modelValue: 'ok', options },
    })
    expect(wrapper.find('.popover').exists()).toBe(false)
    await wrapper.find('.chip-btn').trigger('click')
    expect(wrapper.find('.popover').exists()).toBe(true)
    expect(wrapper.find('.chip-btn').attributes('aria-expanded')).toBe('true')
    expect(wrapper.find('.chip-btn').attributes('aria-controls')).toBe(
      wrapper.find('.popover').attributes('id'),
    )
    const items = wrapper.findAll('.popover-item')
    expect(items.map((i) => i.text())).toEqual(['全部', '正常', '失败'])
  })

  it('selecting an option emits update:modelValue and closes popover', async () => {
    const wrapper = mount(FilterChip, {
      props: { label: '状态', modelValue: 'ok', options },
    })
    await wrapper.find('.chip-btn').trigger('click')
    const errItem = wrapper.findAll('.popover-item').find((i) => i.text() === '失败')
    await errItem!.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['err'])
    expect(wrapper.find('.popover').exists()).toBe(false)
  })

  it('marks active option with aria-selected', async () => {
    const wrapper = mount(FilterChip, {
      props: { label: '状态', modelValue: 'ok', options },
    })
    await wrapper.find('.chip-btn').trigger('click')
    const active = wrapper.find('.popover-item.active')
    expect(active.text()).toBe('正常')
    expect(active.attributes('aria-selected')).toBe('true')
  })

  it('supports keyboard open, arrow navigation, selection, and Escape close', async () => {
    const wrapper = mount(FilterChip, {
      props: { label: '状态', modelValue: 'ok', options },
      attachTo: document.body,
    })
    const button = wrapper.find<HTMLButtonElement>('.chip-btn')

    await button.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.find('.popover').exists()).toBe(true)

    await wrapper.find('.popover').trigger('keydown', { key: 'ArrowDown' })
    await wrapper.find('.popover').trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['err'])
    expect(wrapper.find('.popover').exists()).toBe(false)

    await button.trigger('keydown', { key: 'ArrowDown' })
    expect(wrapper.find('.popover').exists()).toBe(true)
    await wrapper.find('.popover').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('.popover').exists()).toBe(false)
  })
})
