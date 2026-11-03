// tests/unit/features/crawler/poster-gallery.test.ts —— 详情内的 16:9 预览查看器
// 覆盖：打开在指定条目、胶片条切换与高亮、前后翻页（循环）、键盘左右、单条隐藏胶片条、样片舞台、返回详情。

import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

import PosterGallery from '@/features/crawler/components/PosterGallery.vue'
import { buildGalleryItems, type GalleryItem } from '@/features/crawler/gallery'

const COVER = '/admin/crawler/api/posters/1/cover'
const IMAGES = ['https://img.example/1.jpg', 'https://img.example/2.jpg', 'https://img.example/3.jpg']
const VIDEO = 'https://cdn.example/sample.mp4'

// PosterPreviewVideo 的 flush:'post' watcher / nextTick 会在 teardown 后触发，统一 afterEach unmount。
const mounted: VueWrapper[] = []
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

function mountGallery(props: { items: GalleryItem[]; startIndex?: number; title?: string }) {
  const w = mount(PosterGallery, { props, attachTo: document.body })
  mounted.push(w)
  return w
}

const items = buildGalleryItems({ cover: COVER, images: IMAGES })

describe('PosterGallery 查看器', () => {
  it('打开在 startIndex 指定的条目，并显示「i / n」', () => {
    const wrapper = mountGallery({ items, startIndex: 2, title: 'SSIS-001' })
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(IMAGES[1])
    expect(wrapper.get('.poster-gallery-pos').text()).toContain('3 / 4')
    expect(wrapper.text()).toContain('SSIS-001')
  })

  it('胶片条每个条目一格，点击切换舞台并高亮', async () => {
    const wrapper = mountGallery({ items, startIndex: 0 })
    const thumbs = wrapper.findAll('.poster-gallery-thumb')
    expect(thumbs).toHaveLength(4)
    await thumbs[3].trigger('click')
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(IMAGES[2])
    expect(wrapper.findAll('.poster-gallery-thumb')[3].classes()).toContain('active')
    expect(wrapper.findAll('.poster-gallery-thumb')[3].attributes('aria-selected')).toBe('true')
  })

  it('下一张 / 上一张按钮循环翻页', async () => {
    const wrapper = mountGallery({ items, startIndex: 3 })
    await wrapper.get('[data-test="gallery-next"]').trigger('click')
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(COVER)
    await wrapper.get('[data-test="gallery-prev"]').trigger('click')
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(IMAGES[2])
  })

  it('键盘左右方向键翻页', async () => {
    const wrapper = mountGallery({ items, startIndex: 0 })
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(IMAGES[0])
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(COVER)
  })

  it('只有一个条目时不显示胶片条和翻页按钮', () => {
    const wrapper = mountGallery({ items: buildGalleryItems({ cover: COVER }), startIndex: 0 })
    expect(wrapper.find('.poster-gallery-strip').exists()).toBe(false)
    expect(wrapper.find('[data-test="gallery-next"]').exists()).toBe(false)
  })

  it('样片条目在舞台渲染视频，切到图片后视频移除', async () => {
    const withVideo = buildGalleryItems({ cover: COVER, images: IMAGES, videoSrc: VIDEO, videoPoster: COVER })
    const wrapper = mountGallery({ items: withVideo, startIndex: 0 })
    expect(wrapper.get('.poster-gallery-stage video').attributes('src')).toBe(VIDEO)
    await wrapper.findAll('.poster-gallery-thumb')[1].trigger('click')
    expect(wrapper.find('.poster-gallery-stage video').exists()).toBe(false)
  })

  it('「返回详情」发出 back', async () => {
    const wrapper = mountGallery({ items, startIndex: 0 })
    await wrapper.get('[data-test="gallery-back"]').trigger('click')
    expect(wrapper.emitted('back')).toBeTruthy()
  })

  it('没有条目时不渲染', () => {
    expect(mountGallery({ items: [], startIndex: 0 }).find('.poster-gallery').exists()).toBe(false)
  })
})
