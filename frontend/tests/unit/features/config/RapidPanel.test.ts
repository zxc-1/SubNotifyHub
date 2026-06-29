import { describe, expect, it } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'

describe('RapidPanel', () => {
  it('说明直链/302 只代表可取流，不能当作转存成功', () => {
    const wrapper = shallowMount(RapidPanel)

    const text = wrapper.text()
    expect(text).toContain('直链/302')
    expect(text).toContain('不能当作转存成功')
  })
})
