<script setup lang="ts">
// features/crawler/components/PosterImage.vue —— 共享图片原语
// 站外原图易遇防盗链 / mixed-content / 404，统一收敛封面与画廊图的加载与兜底：
// skeleton 占位 → onload 淡入 → onerror 回退链（fallbackSrc → 内置占位 SVG）。
// 只用 :src 绑定，绝不 innerHTML 插外链；统一 referrerpolicy=no-referrer + loading=lazy。

import { computed, ref, watch } from 'vue'

interface Props {
  src: string
  alt?: string
  /** 主图失败后的第一回退（如第三方封面）；再失败落内置占位 */
  fallbackSrc?: string
  lazy?: boolean
}
const props = withDefaults(defineProps<Props>(), { alt: '', lazy: true })
// 主图与 fallbackSrc 都失败、落到内置占位时发出（调用方可据此把这张图移出列表）
const emit = defineEmits<{ failed: [] }>()

// 内置占位：内联 data-URI SVG，绝不引外部资源，避免占位图本身再 404
const PLACEHOLDER =
  'data:image/svg+xml;utf8,' +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="400" viewBox="0 0 300 400">' +
      '<rect width="300" height="400" fill="%231a1a1f"/>' +
      '<path d="M110 180h80v60h-80z" fill="none" stroke="%23444" stroke-width="3"/>' +
      '<circle cx="130" cy="200" r="8" fill="%23444"/>' +
      '<path d="M110 240l25-25 20 20 15-15 20 20" fill="none" stroke="%23444" stroke-width="3"/>' +
      '</svg>',
  )

// 回退阶段：0=主图，1=fallbackSrc，2=内置占位
const stage = ref(0)
const loaded = ref(false)

const currentSrc = computed(() => {
  if (stage.value === 0) return props.src || (props.fallbackSrc ?? PLACEHOLDER)
  if (stage.value === 1 && props.fallbackSrc) return props.fallbackSrc
  return PLACEHOLDER
})

// src 变化时重置状态，重新走加载流程
watch(
  () => props.src,
  () => {
    stage.value = 0
    loaded.value = false
  },
)

function onLoad(): void {
  loaded.value = true
}

function onError(): void {
  if (stage.value === 0 && props.fallbackSrc) {
    stage.value = 1
  } else {
    stage.value = 2
  }
  // 占位图不需要淡入骨架，直接标记已加载避免卡在 skeleton
  if (stage.value === 2) {
    loaded.value = true
    emit('failed')
  }
}
</script>

<template>
  <div class="poster-image" :class="{ loaded }">
    <div v-if="!loaded" class="poster-image-skeleton" data-test="poster-image-skeleton"></div>
    <img
      :src="currentSrc"
      :alt="alt"
      referrerpolicy="no-referrer"
      :loading="lazy ? 'lazy' : 'eager'"
      decoding="async"
      @load="onLoad"
      @error="onError"
    />
  </div>
</template>

<style scoped>
.poster-image {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: var(--surface-2, #1a1a1f);
}
.poster-image-skeleton {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    100deg,
    rgba(255, 255, 255, 0.03) 25%,
    rgba(255, 255, 255, 0.08) 40%,
    rgba(255, 255, 255, 0.03) 60%
  );
  background-size: 200% 100%;
  animation: poster-image-skel 1.4s linear infinite;
}
@keyframes poster-image-skel {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}
.poster-image img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0;
  transition: opacity var(--motion, 0.3s) var(--easing, ease);
}
.poster-image.loaded img {
  opacity: 1;
}
</style>
