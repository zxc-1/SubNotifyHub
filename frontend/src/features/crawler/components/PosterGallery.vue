<script setup lang="ts">
// features/crawler/components/PosterGallery.vue —— 预览图画廊
// 消费详情的 previewUrls：缩略图行 + 点击放大主视图。图统一走 PosterImage 兜底，
// 单张破图不影响其余缩略图。无 previewUrls 时整块不渲染。

import { computed, ref, watch } from 'vue'
import PosterImage from './PosterImage.vue'

interface Props {
  images: string[]
}
const props = withDefaults(defineProps<Props>(), { images: () => [] })

const list = computed(() => props.images.filter((u) => typeof u === 'string' && u.length > 0))
const activeIndex = ref(0)

watch(list, () => {
  activeIndex.value = 0
})

const activeSrc = computed(() => list.value[activeIndex.value] ?? '')

function select(i: number): void {
  activeIndex.value = i
}
</script>

<template>
  <div v-if="list.length > 0" class="poster-gallery">
    <div class="poster-gallery-main">
      <PosterImage :src="activeSrc" alt="预览图" />
    </div>
    <div v-if="list.length > 1" class="poster-gallery-thumbs" role="listbox" aria-label="预览图">
      <button
        v-for="(url, i) in list"
        :key="url + i"
        type="button"
        class="poster-gallery-thumb"
        :class="{ active: i === activeIndex }"
        role="option"
        :aria-selected="i === activeIndex"
        @click="select(i)"
      >
        <PosterImage :src="url" alt="预览缩略图" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.poster-gallery {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.poster-gallery-main {
  width: 100%;
  aspect-ratio: 16 / 10;
  border-radius: var(--radius-md, 8px);
  overflow: hidden;
  background: #000;
}
.poster-gallery-thumbs {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.poster-gallery-thumb {
  width: 64px;
  height: 44px;
  border-radius: var(--radius-sm, 6px);
  overflow: hidden;
  border: 1px solid var(--border);
  padding: 0;
  cursor: pointer;
  transition: border-color var(--motion-fast, 0.15s) var(--easing, ease);
}
.poster-gallery-thumb.active {
  border-color: var(--accent);
}
</style>
