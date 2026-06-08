import { mount } from '@vue/test-utils'
import { describe, it, expect } from 'vitest'
import SkinIcon from '@/components/SkinIcon.vue'

// 共享皮肤两态图标:登录页 SkinToggle 与首页 TopBar 共用同款符号,
// 且图标随当前皮肤切换形态(反映状态),不再是静态雷同图标。
describe('SkinIcon · 皮肤两态图标', () => {
  it('marks the spark variant when skin is spark', () => {
    const w = mount(SkinIcon, { props: { skin: 'spark' } })
    expect(w.find('[data-skin-variant="spark"]').exists()).toBe(true)
    w.unmount()
  })

  it('marks the classic variant when skin is classic', () => {
    const w = mount(SkinIcon, { props: { skin: 'classic' } })
    expect(w.find('[data-skin-variant="classic"]').exists()).toBe(true)
    w.unmount()
  })

  it('renders a different glyph per skin so the icon reflects state', () => {
    const spark = mount(SkinIcon, { props: { skin: 'spark' } })
    const classic = mount(SkinIcon, { props: { skin: 'classic' } })
    expect(spark.html()).not.toBe(classic.html())
    spark.unmount()
    classic.unmount()
  })
})
