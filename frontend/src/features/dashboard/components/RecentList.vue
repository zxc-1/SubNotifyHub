<script setup lang="ts">
// components/RecentList.vue —— 最近入库海报墙（旧版 .poster-grid > .poster-card）

import { computed } from 'vue'
import type { RecentItem } from '../api'

interface Props {
  items: RecentItem[]
  placeholder?: string
}

const props = withDefaults(defineProps<Props>(), {
  placeholder: '/static/img/poster_placeholder.svg',
})

interface PosterVM {
  id: string
  title: string
  poster: string
  meta: string
  tag: string
  episodeLabel: string
  isAdult: boolean
  url: string
}

function identity(item: RecentItem, fallback: string): string {
  return String(
    item.id ??
      item.tmdb_id ??
      item.detail_url ??
      item.adult_detail_url ??
      item.display_title ??
      item.text ??
      fallback,
  )
}

const cards = computed<PosterVM[]>(() =>
  (props.items || []).slice(0, 12).map((it, idx) => {
    const detailUrl = (it.detail_url || it.adult_detail_url || '') as string
    const mediaType = String(it.media_type ?? '').toLowerCase()
    const tag =
      mediaType === 'movie'
        ? '电影'
        : mediaType === 'series' || mediaType === 'episode'
          ? '剧集'
          : ''
    return {
      id: identity(it, String(idx)),
      title: String(it.display_title || it.text || '未知'),
      poster:
        (it.web_cover_url as string | undefined) ||
        (it.poster_url as string | undefined) ||
        (it.cover_url as string | undefined) ||
        props.placeholder,
      meta: String(it.display_meta_line ?? it.meta ?? ''),
      tag,
      episodeLabel: String(it.episode_label || ''),
      isAdult: !!it.is_adult,
      url: detailUrl,
    }
  }),
)

function open(card: PosterVM): void {
  if (!card.url) return
  window.open(card.url, '_blank', 'noopener')
}
</script>

<template>
  <div class="poster-grid">
    <div
      v-if="!cards.length"
      class="empty-state"
      style="grid-column: 1/-1; text-align: center; padding: 40px"
    >
      <div style="color: var(--text-muted); font-size: var(--fs-md)">暂无入库记录</div>
    </div>
    <div
      v-for="(card, i) in cards"
      :key="card.id"
      class="poster-card"
      :style="{ '--stagger-delay': `${Math.min(i, 11) * 30}ms` }"
      :data-poster-id="card.id"
      :data-url="card.url || undefined"
      :data-target="card.url ? '_blank' : undefined"
      @click="open(card)"
    >
      <div class="poster-thumb" :style="{ backgroundImage: `url('${card.poster}')` }" />
      <div class="poster-info">
        <div class="poster-name" :title="card.title">
          <span v-if="card.isAdult" class="adult-badge" aria-label="成人内容">18+</span>
          {{ card.title }}
        </div>
        <div v-if="card.meta" class="poster-meta">{{ card.meta }}</div>
        <div class="poster-tags">
          <span v-if="card.tag" class="poster-tag">{{ card.tag }}</span>
          <span v-if="card.episodeLabel" class="poster-tag episode-tag" data-test="episode-label">
            {{ card.episodeLabel }}
          </span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 近期入库卡片私有样式（从 dashboard.css 迁入，去 .legacy-page-dashboard 前缀）。
   .poster-tag/.adult-badge 同组件逗号组整迁；light 变体 scoped 后 data-v 落在目标元素。
   .poster-info 等未在迁移范围的类仍由 dashboard.css 全局提供。 */
/* 卡片逐张淡入：--stagger-delay 由模板按索引注入（每张 30ms），实现 stagger 进场 */
.poster-card {
  animation: posterCardIn 0.4s var(--easing) both;
  animation-delay: var(--stagger-delay, 0ms);
}
@keyframes posterCardIn {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
@media (prefers-reduced-motion: reduce) {
  .poster-card {
    animation: none;
  }
}
.poster-thumb {
  width: 70px;
  height: 105px;
  flex: 0 0 auto;
  border-radius: 8px;
  background-size: cover;
  background-position: center;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.4);
}
.poster-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.episode-tag {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 16%, transparent);
}
.poster-tag,
.adult-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 3px 8px;
  border-radius: 999px;
  font-size: var(--fs-sm);
  line-height: 1;
}
.poster-tag {
  background: rgba(255, 255, 255, 0.08);
  color: rgba(255, 255, 255, 0.76);
}
.adult-badge {
  background: rgba(239, 68, 68, 0.18);
  color: #fda4af;
}
:root[data-theme='light'] .poster-tag {
  background: rgba(15, 23, 42, 0.06);
  color: var(--muted);
}
:root[data-theme='light'] .adult-badge {
  background: rgba(239, 68, 68, 0.12);
  color: #be123c;
}
</style>
