<script setup lang="ts">
// features/crawler/components/PosterGrid.vue —— 旧版蓝本：static/admin_crawler/src/pages/wall.js
// 结构：纯输出 .poster-grid#posterGrid > .poster-card 列表（empty / pager 由 WallPage 负责）

import { storeToRefs } from 'pinia'
import PosterCard from './PosterCard.vue'
import { useCrawlerStore } from '../store'
import type { Poster } from '../api'

const store = useCrawlerStore()
const { pagedPosters } = storeToRefs(store)

const emit = defineEmits<{
  open: [id: Poster['id']]
  deliver: [id: Poster['id']]
}>()
</script>

<template>
  <div class="poster-grid" id="posterGrid">
    <PosterCard
      v-for="p in pagedPosters"
      :key="p.id"
      :poster="p"
      @open="emit('open', $event)"
      @deliver="emit('deliver', $event)"
    />
  </div>
</template>
