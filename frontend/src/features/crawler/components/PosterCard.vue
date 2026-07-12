<script setup lang="ts">
// features/crawler/components/PosterCard.vue —— 旧版蓝本：static/admin_crawler/src/pages/wall.js poster-card
// 结构：.poster-card > skeleton-cover + img + poster-badge + poster-quick + poster-info-overlay

import { computed } from 'vue'
import PosterImage from './PosterImage.vue'
import type { Poster } from '../api'
import { canDeliver, deliverLabel, displayTitle, primaryNumber } from '../utils'
import { sourceLabel } from '../sourceMap'

interface Props {
  poster: Poster
}
const props = defineProps<Props>()

const emit = defineEmits<{
  open: [id: Poster['id']]
  deliver: [id: Poster['id']]
}>()

const canQuickDeliver = computed(() => canDeliver(props.poster))
const ctaTitle = computed(() => deliverLabel(props.poster))
// 用户可见来源统一走集中 sourceLabel，避免卡片/aria 裸显示 canonical id。
const sourceText = computed(() => sourceLabel(String(props.poster.source ?? '')))
// 标题剥离开头冗余的 番号/[BT]/(来源) 噪声，番号与来源已由 chip 单独承载。
const titleText = computed(() => displayTitle(props.poster.title, props.poster.number))
// chip 只展示收敛后的主番号（去逗号双写法/过量前导零），完整番号留详情页。
const numberText = computed(() => primaryNumber(props.poster.number))

const STATUS_LABEL: Record<string, string> = {
  new: '新',
  delivered: '已投递',
  queued: '投递中',
  failed: '重投',
}

function onKey(e: KeyboardEvent): void {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    emit('open', props.poster.id)
  } else if (e.key.toLowerCase() === 'd') {
    e.preventDefault()
    if (canQuickDeliver.value) emit('deliver', props.poster.id)
  }
}
</script>

<template>
  <div
    class="poster-card"
    :data-id="poster.id"
    tabindex="0"
    role="button"
    :aria-label="`${poster.title}（${sourceText}）`"
    @click="emit('open', poster.id)"
    @keydown="onKey"
  >
    <PosterImage class="poster-card-cover" :src="poster.cover" :alt="poster.title" />
    <span
      v-if="poster.status && STATUS_LABEL[String(poster.status)]"
      class="poster-badge"
      :class="String(poster.status)"
    >
      {{ STATUS_LABEL[String(poster.status)] }}
    </span>
    <span v-if="poster.emby" class="poster-emby-badge" title="已入库 Emby" aria-label="已入库 Emby">
      Emby
    </span>
    <button
      class="poster-quick"
      type="button"
      data-act="deliver"
      :title="ctaTitle"
      :aria-label="ctaTitle"
      :disabled="!canQuickDeliver"
      @click.stop="canQuickDeliver && emit('deliver', poster.id)"
    >
      <svg
        fill="none"
        stroke="currentColor"
        stroke-width="2.4"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4" />
        <path d="M7 10l5 5 5-5" />
        <path d="M12 15V3" />
      </svg>
    </button>
    <div class="poster-info-overlay">
      <div v-if="titleText" class="poster-title">{{ titleText }}</div>
      <div class="poster-chips">
        <span v-if="numberText" class="chip chip-number">{{ numberText }}</span>
        <span class="chip chip-source">{{ sourceText }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 海报卡私有样式（原 crawler.css wall 段主体迁入，去 .legacy-page-crawler 前缀）。
   .poster-card / skeleton-cover / img / poster-badge(+状态) / poster-quick / poster-info-overlay 均在本组件模板内。
   @keyframes skel / shimmer 为 crawler 私有，随用随迁（Vue scoped 同块改名 keyframe 与 animation 引用）；
   .poster-quick.is-loading svg 的 spin 走 shell.css 全局 @keyframes spin（本块不再重复定义）。
   .poster-card .skeleton-cover(skel) 比 .skeleton-cover(shimmer) 更具体，实际生效前者——忠实保留原有层级。 */
.poster-card {
  position: relative;
  aspect-ratio: 3 / 4;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  cursor: pointer;
  transition:
    transform var(--motion) var(--easing),
    border-color var(--motion-fast) var(--easing),
    box-shadow var(--motion) var(--easing);
}
.poster-card:hover {
  transform: translateY(-3px);
  border-color: var(--accent);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5);
}
.poster-card .skeleton-cover {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    100deg,
    rgba(255, 255, 255, 0.03) 25%,
    rgba(255, 255, 255, 0.08) 40%,
    rgba(255, 255, 255, 0.03) 60%
  );
  background-size: 200% 100%;
  animation: skel 1.4s linear infinite;
}
@keyframes skel {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}
.poster-card-cover {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.poster-card-cover :deep(img) {
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform var(--motion) var(--easing);
}
.poster-card:hover .poster-card-cover :deep(img) {
  transform: scale(1.06);
}
/* 信息 overlay 浮在图上：渐变收薄，尽量少挡人物主体 */
.poster-info-overlay {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 34px 10px 10px;
  background: linear-gradient(
    to top,
    rgba(0, 0, 0, 0.86) 0%,
    rgba(0, 0, 0, 0.4) 55%,
    transparent 100%
  );
  pointer-events: none;
}
.poster-info-overlay .poster-title {
  font-size: var(--fs-sm);
  font-weight: 600;
  line-height: 1.4;
  color: #fff;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin-bottom: 8px;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.6);
}
/* 番号/来源统一胶囊 chip */
.poster-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}
.poster-chips .chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 1.5;
  border-radius: var(--radius-pill);
  background: rgba(255, 255, 255, 0.14);
  color: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
.poster-chips .chip-number {
  font-family: 'SF Mono', ui-monospace, monospace;
  letter-spacing: 0.02em;
  color: #fff;
}
/* 状态徽章：统一胶囊风格（颜色编码状态） */
.poster-badge {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  font-size: var(--fs-xs);
  font-weight: 600;
  border-radius: var(--radius-pill);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.12);
  color: #fff;
  cursor: default;
  transition: transform var(--motion-fast) var(--easing);
}
.poster-badge::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.9;
}
.poster-badge.new {
  background: color-mix(in srgb, var(--accent) 85%, transparent);
  color: #fff;
}
.poster-badge.delivered {
  background: rgba(34, 197, 94, 0.85);
  color: #fff;
}
.poster-badge.queued {
  background: rgba(59, 130, 246, 0.85);
  color: #fff;
}
.poster-badge.failed {
  background: rgba(239, 68, 68, 0.85);
  color: #fff;
  cursor: pointer;
}
.poster-badge.failed:hover {
  transform: translateY(-1px);
}
/* 右上角 Emby 入库角标：从底部 chip 行移出，避免挤爆信息行导致卡片高低不齐、时间被裁 */
.poster-emby-badge {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  font-size: var(--fs-xs);
  font-weight: 600;
  border-radius: var(--radius-pill);
  background: rgba(34, 197, 94, 0.85);
  color: #fff;
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.12);
  cursor: default;
}
.poster-emby-badge::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.9;
}
/* 右下角常驻 quick-deliver 圆形按钮 */
.poster-quick {
  position: absolute;
  right: 10px;
  bottom: 10px;
  z-index: 3;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.2);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all var(--motion-fast) var(--easing);
  opacity: 0.85;
}
.poster-quick:hover {
  opacity: 1;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  border-color: transparent;
  transform: scale(1.06);
  box-shadow: 0 6px 16px var(--accent-glow);
}
.poster-quick:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
}
.poster-quick:disabled:hover {
  background: rgba(0, 0, 0, 0.55);
  border-color: rgba(255, 255, 255, 0.2);
}
.poster-quick svg {
  width: 20px;
  height: 20px;
}
.poster-quick.is-loading {
  pointer-events: none;
  opacity: 0.6;
}
.poster-quick.is-loading svg {
  animation: spin 0.8s linear infinite;
}
/* Shimmer skeleton（注：被上方更具体的 .poster-card .skeleton-cover 覆盖，仅 border-radius/light 生效，忠实保留） */
.skeleton-cover {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    110deg,
    rgba(255, 255, 255, 0.04) 0%,
    rgba(255, 255, 255, 0.1) 40%,
    rgba(255, 255, 255, 0.04) 80%
  );
  background-size: 200% 100%;
  animation: shimmer 1.6s linear infinite;
  border-radius: inherit;
}
:root[data-theme='light'] .skeleton-cover {
  background: linear-gradient(
    110deg,
    rgba(15, 23, 42, 0.04) 0%,
    rgba(15, 23, 42, 0.08) 40%,
    rgba(15, 23, 42, 0.04) 80%
  );
  background-size: 200% 100%;
}
@keyframes shimmer {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}
</style>
