<script setup lang="ts">
// features/crawler/components/PosterPreviewVideo.vue —— 详情左列样片预览（P1-A）
// 只渲染已通过后端 sanitizer 且前端 safeExternalUrl 复核的 http(s) 样片 URL。
// 安全约束：controls + muted + preload=none + referrerpolicy=no-referrer；
// 不 autoplay/loop、不 crossorigin=use-credentials。volume 非 HTML attr，
// 经 clamp(0..1) 写入 element。error 后隐藏视频，换成占满舞台的失败态（封面虚化垫底 + 居中提示）；
// src 变化重置 error 状态并重新应用 volume。

import { computed, nextTick, onMounted, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import { safeExternalUrl } from '../searchProviders'

interface Props {
  src?: string
  poster?: string
  volume?: number
  enabled?: boolean
}
// enabled 默认 true。注意 Vue 会把「未传入的 Boolean 类型 prop」强制为 false，
// 因此必须显式 withDefaults，否则 `enabled !== false` 在未传时恒为 false。
const props = withDefaults(defineProps<Props>(), { enabled: true })

const videoEl = ref<HTMLVideoElement | null>(null)
const failed = ref(false)

const safeSrc = computed(() => safeExternalUrl(props.src))
const safePoster = computed(() => safeExternalUrl(props.poster) || undefined)
const visible = computed(() => props.enabled !== false && !!safeSrc.value && !failed.value)

function clamp01(v: number | undefined): number {
  if (typeof v !== 'number' || !Number.isFinite(v)) return 0
  return Math.min(1, Math.max(0, v))
}

function applyVolume(): void {
  const el = videoEl.value
  if (el) el.volume = clamp01(props.volume)
}

function onError(): void {
  failed.value = true
}

// src 变化：重置错误状态，等 DOM 重新挂载 <video> 后再应用音量。
watch(
  () => props.src,
  async () => {
    failed.value = false
    await nextTick()
    applyVolume()
  },
)

// 首次挂载与后续 <video> 出现 / volume 变化时同步音量到 element。
onMounted(applyVolume)
watch([videoEl, () => props.volume], applyVolume, { flush: 'post' })
</script>

<template>
  <div v-if="visible" class="poster-preview-video">
    <video
      ref="videoEl"
      :src="safeSrc"
      :poster="safePoster"
      controls
      muted
      preload="none"
      referrerpolicy="no-referrer"
      @error="onError"
    />
  </div>
  <div v-else-if="enabled !== false && !!safeSrc && failed" class="poster-preview-video is-failed" role="status">
    <img v-if="safePoster" class="poster-preview-video-backdrop" :src="safePoster" alt="" referrerpolicy="no-referrer" />
    <span class="poster-preview-video-hint">
      <Icon name="film" :size="15" />
      样片不可用
    </span>
  </div>
</template>

<style scoped>
.poster-preview-video {
  width: 100%;
}
.poster-preview-video video {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  max-height: 40dvh;
  object-fit: contain;
  background: #000;
  border-radius: var(--radius-md, 8px);
}
.poster-preview-video.is-failed {
  position: relative;
  aspect-ratio: 16 / 9;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  background: #000;
  border-radius: var(--radius-md, 8px);
}
/* 父级查看器对舞台里的 img 统一 contain；背景图要铺满并虚化，选择器加一级压过它 */
.poster-preview-video.is-failed .poster-preview-video-backdrop {
  position: absolute;
  top: -24px;
  left: -24px;
  width: calc(100% + 48px);
  height: calc(100% + 48px);
  /* 全局 img { max-width: 100% }（design/base.css）会把宽度截回 100%，右边露出 24px 没虚化的竖边 */
  max-width: none;
  max-height: none;
  object-fit: cover;
  filter: blur(22px) brightness(0.45) saturate(1.2);
  border-radius: 0;
}
.poster-preview-video-hint {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  font-weight: 600;
  color: rgba(255, 255, 255, 0.9);
  background: rgba(10, 10, 12, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.12);
}
</style>
