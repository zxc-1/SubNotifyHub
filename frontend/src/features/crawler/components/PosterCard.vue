<script setup lang="ts">
// features/crawler/components/PosterCard.vue —— 旧版蓝本：static/admin_crawler/src/pages/wall.js poster-card
// 结构：.poster-card > skeleton-cover + img + poster-badge + poster-quick + poster-info-overlay

import { computed } from 'vue'
import type { Poster } from '../api'
import { canDeliver, deliverLabel, formatTime } from '../utils'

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

function onImgLoad(e: Event): void {
  const img = e.target as HTMLImageElement
  img.classList.add('loaded')
  const sk = img.previousElementSibling as HTMLElement | null
  if (sk) sk.style.display = 'none'
}
</script>

<template>
  <div
    class="poster-card"
    :data-id="poster.id"
    tabindex="0"
    role="button"
    :aria-label="`${poster.title}（${poster.source}）`"
    @click="emit('open', poster.id)"
    @keydown="onKey"
  >
    <div class="skeleton-cover"></div>
    <img
      :src="poster.cover"
      :alt="poster.title"
      loading="lazy"
      decoding="async"
      @load="onImgLoad"
    />
    <span
      v-if="poster.status && STATUS_LABEL[String(poster.status)]"
      class="poster-badge"
      :class="String(poster.status)"
    >
      {{ STATUS_LABEL[String(poster.status)] }}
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
      <div class="poster-title">{{ poster.title }}</div>
      <div class="poster-meta">
        <span>{{ poster.source }}</span>
        <template v-if="poster.section">
          <span class="dot"></span>
          <span>{{ poster.section }}</span>
        </template>
        <span class="dot"></span>
        <span>{{ formatTime(poster.ts) }}</span>
      </div>
    </div>
  </div>
</template>
