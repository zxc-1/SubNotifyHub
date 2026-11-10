// tests/unit/features/crawler/poster-image.test.ts —— PosterImage 图片兜底原语
// 覆盖：skeleton→onload→onerror 回退链、referrerpolicy、lazy。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterImage from '@/features/crawler/components/PosterImage.vue'

describe('PosterImage', () => {
  it('renders img with no-referrer policy and lazy loading', () => {
    const wrapper = mount(PosterImage, {
      props: { src: 'https://img.example/cover.jpg', alt: 'cover' },
    })
    const img = wrapper.get('img')
    expect(img.attributes('referrerpolicy')).toBe('no-referrer')
    expect(img.attributes('loading')).toBe('lazy')
    expect(img.attributes('src')).toBe('https://img.example/cover.jpg')
  })

  it('falls back to placeholder when image load fails and keeps referrerpolicy no-referrer', async () => {
    const wrapper = mount(PosterImage, {
      props: { src: 'https://bad.example/cover.jpg', alt: 'cover', fallbackSrc: '/placeholder.svg' },
    })
    const img = wrapper.get('img')
    expect(img.attributes('referrerpolicy')).toBe('no-referrer')
    await img.trigger('error')
    expect(wrapper.get('img').attributes('src')).toBe('/placeholder.svg')
  })

  it('reveals image (drops skeleton) after successful load', async () => {
    const wrapper = mount(PosterImage, {
      props: { src: 'https://img.example/cover.jpg', alt: 'cover' },
    })
    // 加载前有 skeleton 占位
    expect(wrapper.find('[data-test="poster-image-skeleton"]').exists()).toBe(true)
    await wrapper.get('img').trigger('load')
    // 加载后 skeleton 消失
    expect(wrapper.find('[data-test="poster-image-skeleton"]').exists()).toBe(false)
  })

  it('uses a built-in placeholder when fallbackSrc is not provided and load fails', async () => {
    const wrapper = mount(PosterImage, {
      props: { src: 'https://bad.example/cover.jpg', alt: 'cover' },
    })
    await wrapper.get('img').trigger('error')
    const src = wrapper.get('img').attributes('src') ?? ''
    // 内置占位：data-URI 或本地占位路径，绝不留原破图 URL
    expect(src).not.toBe('https://bad.example/cover.jpg')
    expect(src.length).toBeGreaterThan(0)
  })

  it('emits failed only after every source is exhausted (fallback tried first)', async () => {
    const wrapper = mount(PosterImage, {
      props: { src: 'https://bad.example/cover.jpg', fallbackSrc: '/also-bad.jpg' },
    })
    await wrapper.get('img').trigger('error')
    expect(wrapper.emitted('failed')).toBeUndefined()
    await wrapper.get('img').trigger('error')
    expect(wrapper.emitted('failed')).toHaveLength(1)
  })

  it('emits failed once when the only source fails', async () => {
    const wrapper = mount(PosterImage, { props: { src: 'https://bad.example/p.jpg' } })
    await wrapper.get('img').trigger('error')
    expect(wrapper.emitted('failed')).toHaveLength(1)
  })
})
