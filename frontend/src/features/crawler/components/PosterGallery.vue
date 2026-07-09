<script setup lang="ts">
// features/crawler/components/PosterGallery.vue —— 预览图画廊（方案1：无独立大图）
// 缩略图网格：lead 插槽（如样片视频）作首格 + 每张预览图一个缩略图；点缩略图开 lightbox 放大。
// 图统一走 PosterImage 兜底，单张破图不影响其余；无 previewUrls 且无 lead 插槽时整块不渲染。
// lightbox 内联渲染（不 teleport）：显示原图、可关闭、前后切换并回环。

import { computed, ref } from 'vue'
import PosterImage from './PosterImage.vue'

interface Props {
  images: string[]
}
const props = withDefaults(defineProps<Props>(), { images: () => [] })

const list = computed(() => props.images.filter((u) => typeof u === 'string' && u.length > 0))

// lightbox 状态：null 表示关闭，否则为当前查看的图片下标。
const activeIndex = ref<number | null>(null)
const isOpen = computed(() => activeIndex.value !== null)
const activeSrc = computed(() =>
  activeIndex.value === null ? '' : (list.value[activeIndex.value] ?? ''),
)

function open(i: number): void {
  activeIndex.value = i
}
function close(): void {
  activeIndex.value = null
}
function next(): void {
  if (activeIndex.value === null || list.value.length === 0) return
  activeIndex.value = (activeIndex.value + 1) % list.value.length
}
function prev(): void {
  if (activeIndex.value === null || list.value.length === 0) return
  activeIndex.value = (activeIndex.value - 1 + list.value.length) % list.value.length
}
</script>

<template>
  <div v-if="list.length > 0 || $slots.lead" class="poster-gallery">
    <div class="poster-gallery-thumbs" role="listbox" aria-label="预览图">
      <div v-if="$slots.lead" class="poster-gallery-lead">
        <slot name="lead" />
      </div>
      <button
        v-for="(url, i) in list"
        :key="url + i"
        type="button"
        class="poster-gallery-thumb"
        role="option"
        :aria-selected="i === activeIndex"
        @click="open(i)"
      >
        <PosterImage :src="url" alt="预览缩略图" />
      </button>
    </div>

    <div
      v-if="isOpen"
      class="poster-lightbox"
      role="dialog"
      aria-modal="true"
      aria-label="预览图查看器"
      @click.self="close"
    >
      <button
        class="poster-lightbox-close"
        type="button"
        aria-label="关闭"
        @click="close"
      >
        ×
      </button>
      <button
        v-if="list.length > 1"
        class="poster-lightbox-prev"
        type="button"
        aria-label="上一张"
        @click="prev"
      >
        ‹
      </button>
      <div class="poster-lightbox-stage">
        <PosterImage :src="activeSrc" alt="预览图" />
      </div>
      <button
        v-if="list.length > 1"
        class="poster-lightbox-next"
        type="button"
        aria-label="下一张"
        @click="next"
      >
        ›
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
.poster-gallery-thumbs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.poster-gallery-lead {
  grid-column: 1 / -1;
}
.poster-gallery-thumb {
  aspect-ratio: 16 / 9;
  border-radius: var(--radius-sm, 6px);
  overflow: hidden;
  border: 1px solid var(--border);
  padding: 0;
  cursor: pointer;
  opacity: 0.85;
  transition:
    border-color var(--motion-fast, 0.15s) var(--easing, ease),
    opacity var(--motion-fast, 0.15s) var(--easing, ease);
}
.poster-gallery-thumb:hover {
  opacity: 1;
  border-color: var(--accent);
}

.poster-lightbox {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 24px;
  background: rgba(0, 0, 0, 0.86);
}
.poster-lightbox-stage {
  max-width: min(90vw, 1200px);
  max-height: 90dvh;
  display: flex;
  align-items: center;
  justify-content: center;
}
.poster-lightbox-stage :deep(img) {
  max-width: 100%;
  max-height: 90dvh;
  object-fit: contain;
}
.poster-lightbox-close,
.poster-lightbox-prev,
.poster-lightbox-next {
  border: 1px solid rgba(255, 255, 255, 0.24);
  background: rgba(0, 0, 0, 0.4);
  color: #fff;
  cursor: pointer;
  border-radius: var(--radius-pill, 999px);
  display: flex;
  align-items: center;
  justify-content: center;
}
.poster-lightbox-close {
  position: absolute;
  top: 16px;
  right: 16px;
  width: 40px;
  height: 40px;
  font-size: 22px;
  line-height: 1;
}
.poster-lightbox-prev,
.poster-lightbox-next {
  width: 48px;
  height: 48px;
  font-size: 28px;
  line-height: 1;
  flex: none;
}
.poster-lightbox-close:hover,
.poster-lightbox-prev:hover,
.poster-lightbox-next:hover {
  background: rgba(255, 255, 255, 0.16);
}
</style>
