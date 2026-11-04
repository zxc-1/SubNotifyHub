<script setup lang="ts">
// features/crawler/components/PosterGallery.vue —— 详情内的 16:9 预览查看器
// 横版预览图回到自己的 16:9 舞台（不再塞进竖版 3:4 框里留黑边）；样片 / 封面 / 预览共用一个舞台。
// 在同一个弹层里切换（不新增独立 lightbox）：顶栏「返回详情」，左右按钮与方向键翻页（循环），底部胶片条。

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import PosterImage from './PosterImage.vue'
import PosterPreviewVideo from './PosterPreviewVideo.vue'
import type { GalleryItem, GalleryKind } from '../gallery'

const props = withDefaults(
  defineProps<{
    items: GalleryItem[]
    startIndex?: number
    title?: string
    videoVolume?: number
  }>(),
  { startIndex: 0, title: '', videoVolume: 0.2 },
)
const emit = defineEmits<{ back: [] }>()

const KIND_LABEL: Record<GalleryKind, string> = { video: '样片', cover: '封面', preview: '预览' }

function clampIndex(i: number): number {
  const n = props.items.length
  return n ? Math.min(Math.max(0, i), n - 1) : 0
}

const index = ref(clampIndex(props.startIndex))
watch(
  () => [props.startIndex, props.items.length],
  () => {
    index.value = clampIndex(props.startIndex)
  },
)

const active = computed<GalleryItem | null>(() => props.items[index.value] ?? null)
const multi = computed(() => props.items.length > 1)

function go(delta: number): void {
  const n = props.items.length
  if (n < 2) return
  index.value = (index.value + delta + n) % n
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'ArrowRight') {
    e.preventDefault()
    go(1)
  } else if (e.key === 'ArrowLeft') {
    e.preventDefault()
    go(-1)
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') window.addEventListener('keydown', onKeydown)
})
onBeforeUnmount(() => {
  if (typeof window !== 'undefined') window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div v-if="items.length > 0" class="poster-gallery">
    <div class="poster-gallery-bar">
      <button type="button" class="poster-gallery-back" data-test="gallery-back" @click="emit('back')">
        <Icon name="chevronLeft" :size="15" />
        返回详情
      </button>
      <b v-if="title" class="poster-gallery-title">{{ title }}</b>
      <span class="poster-gallery-pos" aria-live="polite">
        {{ active ? KIND_LABEL[active.kind] : '' }} {{ index + 1 }} / {{ items.length }}
      </span>
    </div>

    <div class="poster-gallery-stage">
      <PosterPreviewVideo
        v-if="active?.type === 'video'"
        :src="active.src"
        :poster="active.poster"
        :volume="videoVolume"
      />
      <PosterImage v-else-if="active" :key="active.src" :src="active.src" :alt="`${KIND_LABEL[active.kind]} ${index + 1}`" :lazy="false" />
      <template v-if="multi">
        <button type="button" class="poster-gallery-nav is-prev" data-test="gallery-prev" aria-label="上一张" @click="go(-1)">
          <Icon name="chevronLeft" :size="20" />
        </button>
        <button type="button" class="poster-gallery-nav is-next" data-test="gallery-next" aria-label="下一张" @click="go(1)">
          <Icon name="chevronRight" :size="20" />
        </button>
      </template>
    </div>

    <div v-if="multi" class="poster-gallery-strip" role="listbox" aria-label="预览">
      <button
        v-for="(item, i) in items"
        :key="item.type + item.src + i"
        type="button"
        class="poster-gallery-thumb"
        :class="{ active: i === index }"
        role="option"
        :aria-selected="i === index ? 'true' : 'false'"
        :aria-label="`${KIND_LABEL[item.kind]} ${i + 1}`"
        @click="index = i"
      >
        <PosterImage :src="item.type === 'video' ? (item.poster ?? '') : item.src" alt="" />
        <span v-if="item.type === 'video'" class="poster-gallery-play" aria-hidden="true">
          <Icon name="play" :size="12" />
        </span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.poster-gallery {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px 20px;
}
.poster-gallery-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-right: 48px;
  font-size: var(--fs-base);
  color: var(--muted);
}
.poster-gallery-back {
  height: 34px;
  padding: 0 14px 0 10px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.poster-gallery-back:hover {
  background: var(--surface-3);
}
.poster-gallery-title {
  font-weight: 600;
  color: var(--text);
}
.poster-gallery-pos {
  font-variant-numeric: tabular-nums;
}
.poster-gallery-stage {
  position: relative;
  aspect-ratio: 16 / 9;
  max-height: calc(90dvh - 220px);
  border-radius: 12px;
  overflow: hidden;
  background: #000;
}
.poster-gallery-stage :deep(.poster-image),
.poster-gallery-stage :deep(.poster-preview-video) {
  width: 100%;
  height: 100%;
  background: transparent;
}
.poster-gallery-stage :deep(img),
.poster-gallery-stage :deep(video) {
  width: 100%;
  height: 100%;
  max-height: none;
  object-fit: contain;
  border-radius: 0;
}
.poster-gallery-nav {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  width: 42px;
  height: 42px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: rgba(10, 10, 12, 0.5);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  transition: background var(--motion-fast) var(--easing);
}
.poster-gallery-nav:hover {
  background: rgba(10, 10, 12, 0.72);
}
.poster-gallery-nav.is-prev {
  left: 14px;
}
.poster-gallery-nav.is-next {
  right: 14px;
}
.poster-gallery-strip {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  scrollbar-width: none;
  padding: 2px;
}
.poster-gallery-strip::-webkit-scrollbar {
  display: none;
}
.poster-gallery-thumb {
  position: relative;
  flex: none;
  width: 104px;
  aspect-ratio: 16 / 9;
  padding: 0;
  border-radius: 7px;
  overflow: hidden;
  opacity: 0.55;
  box-shadow: inset 0 0 0 1px var(--border);
  transition: opacity var(--motion-fast) var(--easing);
}
.poster-gallery-thumb:hover {
  opacity: 0.85;
}
.poster-gallery-thumb.active {
  opacity: 1;
  box-shadow: 0 0 0 2px var(--text);
}
.poster-gallery-play {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: rgba(0, 0, 0, 0.3);
  pointer-events: none;
}
@media (max-width: 767px) {
  .poster-gallery {
    padding: 16px 14px 18px;
  }
  .poster-gallery-title {
    display: none;
  }
}
</style>
