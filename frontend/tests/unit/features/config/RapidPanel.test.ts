import { describe, expect, it } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'

function mountPanel() {
  return shallowMount(RapidPanel, {
    global: {
      stubs: {
        RapidCapabilityStatus: {
          name: 'RapidCapabilityStatus',
          template: '<div data-test="rapid-capabilities" />',
        },
      },
    },
  })
}

describe('RapidPanel', () => {
  it('说明直链/302 只代表可取流，不能当作转存成功', () => {
    const wrapper = mountPanel()

    const text = wrapper.text()
    expect(text).toContain('直链/302')
    expect(text).toContain('不能当作转存成功')
  })

  it('使用只读 capability 状态替代可编辑白名单', () => {
    const wrapper = mountPanel()

    expect(wrapper.findComponent({ name: 'FieldList' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain(['动态 OpenList provider', '白名单'].join(' '))
    expect(wrapper.findComponent(RapidCapabilityStatus).exists()).toBe(true)
  })
})
