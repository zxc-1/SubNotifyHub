// tests/unit/features/crawler/poster-gallery.test.ts —— 预览图画廊（主图 + 单行缩略图切换）
// 覆盖：主图舞台默认显示封面、缩略图单行（封面 + 每张预览图各一格）、点缩略图替换主图、
// 高亮当前缩略图、无 lightbox、无内容不渲染、单图隐藏缩略条、样片视频并入首格与舞台。

import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'

import PosterGallery from '@/features/crawler/components/PosterGallery.vue'

const IMAGES = ['https://img.example/1.jpg', 'https://img.example/2.jpg', 'https://img.example/3.jpg']
const COVER = 'https://img.example/cover.jpg'
const VIDEO = 'https://cdn.example/sample.mp4'

// PosterPreviewVideo 的 flush:'post' watcher / nextTick 会在 teardown 后触发，
// 统一 afterEach unmount，避免访问已销毁 document 的 unhandled error。
const mounted: VueWrapper[] = []
function track<T extends VueWrapper>(wrapper: T): T {
  mounted.push(wrapper)
  return wrapper
}
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

function mountGallery(props: Record<string, unknown>) {
  return track(mount(PosterGallery, { props }))
}

describe('PosterGallery', () => {
  it('shows the cover in the main stage by default', () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES })
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(COVER)
  })

  it('renders one thumbnail per cover+image inside a single strip', () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES })
    expect(wrapper.find('.poster-gallery-strip').exists()).toBe(true)
    // 封面 + 3 张预览
    expect(wrapper.findAll('.poster-gallery-thumb')).toHaveLength(4)
  })

  it('replaces the main stage image when a thumbnail is clicked', async () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES })
    // items: cover(0), img1(1), img2(2), img3(3)
    await wrapper.findAll('.poster-gallery-thumb')[2].trigger('click')
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(IMAGES[1])
  })

  it('marks the active thumbnail', async () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES })
    await wrapper.findAll('.poster-gallery-thumb')[1].trigger('click')
    expect(wrapper.findAll('.poster-gallery-thumb')[1].classes()).toContain('active')
  })

  it('does not open a lightbox overlay on thumbnail click', async () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES })
    await wrapper.findAll('.poster-gallery-thumb')[1].trigger('click')
    expect(wrapper.find('.poster-lightbox').exists()).toBe(false)
  })

  it('does not render the gallery with no cover, images or video', () => {
    const wrapper = mountGallery({ cover: '', images: [] })
    expect(wrapper.find('.poster-gallery').exists()).toBe(false)
  })

  it('hides the thumbnail strip when there is only a single item', () => {
    const wrapper = mountGallery({ cover: COVER, images: [] })
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(COVER)
    expect(wrapper.find('.poster-gallery-strip').exists()).toBe(false)
  })

  it('shows the sample video in the main stage by default and as the first thumbnail', () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES, videoSrc: VIDEO, videoPoster: COVER })
    expect(wrapper.find('.poster-gallery-stage video').exists()).toBe(true)
    // video + cover + 3 张预览
    expect(wrapper.findAll('.poster-gallery-thumb')).toHaveLength(5)
  })

  it('switches from the sample video to an image thumbnail', async () => {
    const wrapper = mountGallery({ cover: COVER, images: IMAGES, videoSrc: VIDEO, videoPoster: COVER })
    // items: video(0), cover(1), img1(2)...
    await wrapper.findAll('.poster-gallery-thumb')[1].trigger('click')
    expect(wrapper.find('.poster-gallery-stage video').exists()).toBe(false)
    expect(wrapper.get('.poster-gallery-stage img').attributes('src')).toBe(COVER)
  })
})
