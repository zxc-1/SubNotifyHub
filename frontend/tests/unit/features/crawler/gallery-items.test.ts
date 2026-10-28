// tests/unit/features/crawler/gallery-items.test.ts —— 详情预览条与查看器共用的条目构造

import { describe, expect, it } from 'vitest'
import { buildGalleryItems } from '@/features/crawler/gallery'

const COVER = '/admin/crawler/api/posters/1/cover'
const IMAGES = ['https://img.example/1.jpg', 'https://img.example/2.jpg']
const VIDEO = 'https://cdn.example/sample.mp4'

describe('buildGalleryItems', () => {
  it('顺序为 样片 → 封面 → 预览图，并标注 kind', () => {
    const items = buildGalleryItems({ cover: COVER, images: IMAGES, videoSrc: VIDEO, videoPoster: COVER })
    expect(items.map((it) => it.kind)).toEqual(['video', 'cover', 'preview', 'preview'])
    expect(items[0]).toMatchObject({ type: 'video', src: VIDEO, poster: COVER })
    expect(items[1]).toMatchObject({ type: 'image', src: COVER })
  })

  it('去掉空串并按 src 去重（预览图与封面重复时只保留封面）', () => {
    const items = buildGalleryItems({ cover: COVER, images: ['', COVER, IMAGES[0], ` ${IMAGES[0]} `] })
    expect(items.map((it) => it.src)).toEqual([COVER, IMAGES[0]])
  })

  it('不安全的样片地址不进入条目', () => {
    const items = buildGalleryItems({ cover: COVER, videoSrc: 'javascript:alert(1)' })
    expect(items.some((it) => it.type === 'video')).toBe(false)
  })

  it('什么都没有时返回空数组', () => {
    expect(buildGalleryItems({})).toEqual([])
  })
})
