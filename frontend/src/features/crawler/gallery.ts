// features/crawler/gallery.ts —— 详情预览条与查看器共用的条目构造
// 顺序：样片（通过 safe 复核才收）→ 封面 → 预览图；图片去空、去重。
// kind 供查看器标注「样片 / 封面 / 预览」，预览条据此排除封面（封面已在 hero 展示）。

import { safeExternalUrl } from './searchProviders'

export type GalleryKind = 'video' | 'cover' | 'preview'

export interface GalleryItem {
  type: 'video' | 'image'
  kind: GalleryKind
  src: string
  poster?: string
}

export interface GalleryInput {
  cover?: string
  images?: string[]
  videoSrc?: string
  videoPoster?: string
}

export function buildGalleryItems(input: GalleryInput): GalleryItem[] {
  const out: GalleryItem[] = []
  const video = safeExternalUrl(input.videoSrc)
  if (video) out.push({ type: 'video', kind: 'video', src: video, poster: input.videoPoster || undefined })
  const seen = new Set<string>()
  const add = (value: unknown, kind: GalleryKind): void => {
    const url = typeof value === 'string' ? value.trim() : ''
    if (!url || seen.has(url)) return
    seen.add(url)
    out.push({ type: 'image', kind, src: url })
  }
  add(input.cover, 'cover')
  for (const img of input.images ?? []) add(img, 'preview')
  return out
}
