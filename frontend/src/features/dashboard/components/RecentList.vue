<script setup lang="ts">
// components/RecentList.vue —— 最近入库海报墙（旧版 .poster-grid > .poster-card）

import { computed } from 'vue'
import type { RecentItem } from '../api'

interface Props {
  items: RecentItem[]
  placeholder?: string
}

const props = withDefaults(defineProps<Props>(), {
  placeholder: 'https://image.tmdb.org/t/p/w342/placeholder.jpg',
})

interface PosterVM {
  id: string
  title: string
  poster: string
  meta: string
  tag: string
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
      <div style="color: var(--text-muted); font-size: 14px">暂无入库记录</div>
    </div>
    <div
      v-for="card in cards"
      :key="card.id"
      class="poster-card"
      :data-poster-id="card.id"
      :data-url="card.url || undefined"
      :data-target="card.url ? '_blank' : undefined"
      @click="open(card)"
    >
      <div class="poster-thumb" :style="{ backgroundImage: `url('${card.poster}')` }" />
      <div class="poster-info">
        <div class="poster-name">
          <span v-if="card.isAdult" class="adult-badge" aria-label="成人内容">18+</span>
          {{ card.title }}
        </div>
        <div v-if="card.meta" class="poster-meta">{{ card.meta }}</div>
        <div class="poster-tags">
          <span v-if="card.tag" class="poster-tag">{{ card.tag }}</span>
        </div>
      </div>
    </div>
  </div>
</template>
