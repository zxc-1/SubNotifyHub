// RapidPosterThumb 单元测试
// 重点覆盖：有海报出图、加载失败降级占位、无媒体信息时的扩展名角标与图标选择。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RapidPosterThumb from '@/features/rapid/components/RapidPosterThumb.vue'
import type { RapidMediaInfo } from '@/features/rapid/types'

function makeMedia(overrides: Partial<RapidMediaInfo> = {}): RapidMediaInfo {
  return {
    matched: true,
    kind: 'movie',
    title: '沙丘2',
    year: 2024,
    rating: 8.2,
    poster_url: '/poster_cache/p.jpg',
    backdrop_url: null,
    ...overrides,
  }
}

describe('RapidPosterThumb', () => {
  it('有 poster_url 时渲染懒加载图片', () => {
    const wrapper = mount(RapidPosterThumb, {
      props: { media: makeMedia(), fileName: 'Dune.2024.mkv' },
    })

    const img = wrapper.find('img')
    expect(img.exists()).toBe(true)
    expect(img.attributes('src')).toBe('/poster_cache/p.jpg')
    expect(img.attributes('loading')).toBe('lazy')
    expect(wrapper.find('.rapid-poster-placeholder').exists()).toBe(false)
  })

  it('图片加载失败后降级为占位卡', async () => {
    const wrapper = mount(RapidPosterThumb, {
      props: { media: makeMedia(), fileName: 'Dune.2024.mkv' },
    })

    await wrapper.find('img').trigger('error')

    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('.rapid-poster-placeholder').exists()).toBe(true)
  })

  it('无媒体信息时展示占位卡与扩展名角标', () => {
    const wrapper = mount(RapidPosterThumb, {
      props: { media: null, fileName: 'Some.File.MKV' },
    })

    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('.rapid-poster-ext').text()).toBe('MKV')
  })

  it('海报换新后重置失败态（虚拟列表复用同一组件实例）', async () => {
    const wrapper = mount(RapidPosterThumb, {
      props: { media: makeMedia(), fileName: 'a.mkv' },
    })
    await wrapper.find('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)

    await wrapper.setProps({ media: makeMedia({ poster_url: '/poster_cache/b.jpg' }) })

    expect(wrapper.find('img').attributes('src')).toBe('/poster_cache/b.jpg')
  })
})
