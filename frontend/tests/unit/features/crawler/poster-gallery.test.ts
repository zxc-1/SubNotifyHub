// tests/unit/features/crawler/poster-gallery.test.ts —— 预览图画廊（方案1：无独立大图）
// 覆盖：只渲染缩略图网格、无 .poster-gallery-main；lead 插槽首格；点缩略图开 lightbox、
// lightbox 显示原图、可关闭、前后切换；空图无 lead 时整块不渲染。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterGallery from '@/features/crawler/components/PosterGallery.vue'

const IMAGES = ['https://img.example/1.jpg', 'https://img.example/2.jpg', 'https://img.example/3.jpg']

describe('PosterGallery', () => {
  it('renders one thumbnail button per image and no standalone main image', () => {
    const wrapper = mount(PosterGallery, { props: { images: IMAGES } })
    expect(wrapper.findAll('.poster-gallery-thumb')).toHaveLength(3)
    // 方案1：不再有独立大图
    expect(wrapper.find('.poster-gallery-main').exists()).toBe(false)
  })

  it('does not render the gallery when there are no images and no lead slot', () => {
    const wrapper = mount(PosterGallery, { props: { images: [] } })
    expect(wrapper.find('.poster-gallery').exists()).toBe(false)
  })

  it('renders the lead slot as the first cell even without images', () => {
    const wrapper = mount(PosterGallery, {
      props: { images: [] },
      slots: { lead: '<div class="lead-probe">video</div>' },
    })
    expect(wrapper.find('.poster-gallery').exists()).toBe(true)
    expect(wrapper.find('.lead-probe').exists()).toBe(true)
  })

  it('opens a lightbox showing the clicked image at full size', async () => {
    const wrapper = mount(PosterGallery, { props: { images: IMAGES } })
    expect(wrapper.find('.poster-lightbox').exists()).toBe(false)
    await wrapper.findAll('.poster-gallery-thumb')[1].trigger('click')
    const box = wrapper.get('.poster-lightbox')
    expect(box.find('img').attributes('src')).toBe(IMAGES[1])
  })

  it('closes the lightbox via the close button', async () => {
    const wrapper = mount(PosterGallery, { props: { images: IMAGES } })
    await wrapper.findAll('.poster-gallery-thumb')[0].trigger('click')
    expect(wrapper.find('.poster-lightbox').exists()).toBe(true)
    await wrapper.get('.poster-lightbox-close').trigger('click')
    expect(wrapper.find('.poster-lightbox').exists()).toBe(false)
  })

  it('navigates to the next image inside the lightbox', async () => {
    const wrapper = mount(PosterGallery, { props: { images: IMAGES } })
    await wrapper.findAll('.poster-gallery-thumb')[0].trigger('click')
    await wrapper.get('.poster-lightbox-next').trigger('click')
    expect(wrapper.get('.poster-lightbox img').attributes('src')).toBe(IMAGES[1])
  })

  it('navigates to the previous image inside the lightbox and wraps around', async () => {
    const wrapper = mount(PosterGallery, { props: { images: IMAGES } })
    await wrapper.findAll('.poster-gallery-thumb')[0].trigger('click')
    await wrapper.get('.poster-lightbox-prev').trigger('click')
    // 从第 0 张往前应回环到最后一张
    expect(wrapper.get('.poster-lightbox img').attributes('src')).toBe(IMAGES[2])
  })
})
