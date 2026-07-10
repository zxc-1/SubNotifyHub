<script setup lang="ts">
// features/crawler/components/PosterGallery.vue —— 预览图画廊（主图 + 单行缩略图切换）
// 主图舞台默认显示封面（有样片视频时首格为视频）；缩略图单行横向排列，点击替换主图并高亮。
// 图统一走 PosterImage 兜底，单张破图不影响其余；无封面/预览/视频时整块不渲染；只有单格时隐藏缩略条。
// 不再有独立 lightbox：放大即在原地舞台内切换，整页无需滚动。

import { computed, ref, watch } from 'vue'
import PosterImage from './PosterImage.vue'
import PosterPreviewVideo from './PosterPreviewVideo.vue'
import { safeExternalUrl } from '../searchProviders'

interface Props {
  cover?: string
  images?: string[]
  videoSrc?: string
  videoPoster?: string
  videoVolume?: number
}
const props = withDefaults(defineProps<Props>(), {
  cover: '',
  images: () => [],
  videoVolume: 0.2,
})

type GalleryItem = { type: 'video' | 'image'; src: string; poster?: string }

// 舞台条目：样片视频（若安全）→ 封面 → 每张预览图；图统一去空、去重，避免缩略条出现空格/重复。
const items = computed<GalleryItem[]>(() => {
  const out: GalleryItem[] = []
  const video = safeExternalUrl(props.videoSrc)
  if (video) out.push({ type: 'video', src: video, poster: props.videoPoster || undefined })
  const seen = new Set<string>()
  const addImage = (value: unknown): void => {
    const url = typeof value === 'string' ? value.trim() : ''
    if (!url || seen.has(url)) return
    seen.add(url)
    out.push({ type: 'image', src: url })
  }
  addImage(props.cover)
  props.images.forEach(addImage)
  return out
})

const activeIndex = ref(0)
const activeItem = computed<GalleryItem | null>(() => items.value[activeIndex.value] ?? null)

// items 变化（切换影片）时重置到首格，避免下标越界停留在旧片的位置。
watch(items, () => {
  activeIndex.value = 0
})

function select(i: number): void {
  activeIndex.value = i
}
</script>

<template>
  <div v-if="items.length > 0" class="poster-gallery">
    <div class="poster-gallery-stage">
      <PosterPreviewVideo
        v-if="activeItem?.type === 'video'"
        :src="activeItem.src"
        :poster="activeItem.poster"
        :volume="videoVolume"
      />
      <PosterImage v-else-if="activeItem" :src="activeItem.src" alt="预览图" />
    </div>

    <div
      v-if="items.length > 1"
      class="poster-gallery-strip"
      role="listbox"
      aria-label="预览图"
    >
      <button
        v-for="(item, i) in items"
        :key="item.type + item.src + i"
        type="button"
        class="poster-gallery-thumb"
        :class="{ active: i === activeIndex }"
        role="option"
        :aria-selected="i === activeIndex"
        @click="select(i)"
      >
        <PosterImage :src="item.type === 'video' ? (item.poster ?? '') : item.src" alt="预览缩略图" />
        <span v-if="item.type === 'video'" class="poster-gallery-thumb-play" aria-hidden="true">▶</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.poster-gallery {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
/* 主图舞台：竖封优先，用竖版画幅（3:4）让主封面撑满左列，避免宽框里横向留大片黑边。
   宽度由左列决定，高度按画幅推导并以 dvh 兜底封顶；图在框内 contain 居中，切竖封/横图框不跳动。 */
/* 悬浮封面框：细描边 + 大投影 + 微 accent 辉光，让竖封「浮」在氛围底上，去掉硬黑框感。
   底仍用近黑（图 contain 时的留边），但整体靠投影/描边与背景分离。 */
.poster-gallery-stage {
  background: rgba(0, 0, 0, 0.55);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md, 8px);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  flex: 0 0 auto;
  aspect-ratio: 3 / 4;
  max-height: 66dvh;
  box-shadow:
    var(--shadow-lg),
    0 0 0 1px rgba(255, 255, 255, 0.04),
    0 8px 30px var(--accent-glow);
}
.poster-gallery-stage :deep(.poster-image),
.poster-gallery-stage :deep(.poster-preview-video) {
  width: 100%;
  height: 100%;
  background: transparent;
}
.poster-gallery-stage :deep(img) {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.poster-gallery-stage :deep(video) {
  width: 100%;
  height: 100%;
  max-height: none;
  object-fit: contain;
}
/* 缩略图网格：多列自适应、自然流式排列（不 flex 拉伸、不撑高整体）。
   数量多时多排铺开，点击替换主图（交互不变）。 */
.poster-gallery-strip {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(84px, 1fr));
  gap: 8px;
  padding-bottom: 2px;
}
.poster-gallery-thumb {
  position: relative;
  aspect-ratio: 16 / 9;
  border-radius: var(--radius-sm, 6px);
  overflow: hidden;
  border: 1px solid var(--border);
  padding: 0;
  cursor: pointer;
  opacity: 0.75;
  transition:
    border-color var(--motion-fast, 0.15s) var(--easing, ease),
    opacity var(--motion-fast, 0.15s) var(--easing, ease);
}
.poster-gallery-thumb:hover {
  opacity: 1;
  border-color: var(--accent);
}
.poster-gallery-thumb.active {
  opacity: 1;
  border-color: var(--accent);
  box-shadow: 0 0 0 1px var(--accent);
}
.poster-gallery-thumb-play {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  color: #fff;
  text-shadow: 0 1px 4px rgba(0, 0, 0, 0.8);
  background: rgba(0, 0, 0, 0.25);
  pointer-events: none;
}
</style>
