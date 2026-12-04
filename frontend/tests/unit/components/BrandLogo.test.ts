import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import BrandLogo, { type BrandName } from '@/components/BrandLogo.vue'

describe('BrandLogo', () => {
  it.each<BrandName>(['mediahelp', 'forward', 'rex'])(
    '%s 用打包进前端的官方图标，不再画字形',
    (name) => {
      const wrapper = mount(BrandLogo, { props: { name } })

      expect(wrapper.get('img').attributes('src')).toContain(`brands/${name}.png`)
      expect(wrapper.classes()).toContain('has-icon')
      expect(wrapper.text()).toBe('')
    },
  )

  it('MediaHelp 的官方标志是横版透明底，整张放在底板上，不裁切', () => {
    expect(mount(BrandLogo, { props: { name: 'mediahelp' } }).classes()).toContain('is-plate')
    // App Store 的方形图标照旧铺满方块
    expect(mount(BrandLogo, { props: { name: 'forward' } }).classes()).not.toContain('is-plate')
  })

  it('官方图标加载失败时退回字形方块', async () => {
    const wrapper = mount(BrandLogo, { props: { name: 'forward' } })
    await wrapper.get('img').trigger('error')

    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text().length).toBeGreaterThan(0)
  })
})
