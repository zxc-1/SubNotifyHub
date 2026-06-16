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

<style scoped>
/* 海报墙网格容器私有样式（原 crawler.css wall 段 .poster-grid + ≤768px 迁入，去 .legacy-page-crawler 前缀）。
   .poster-grid 在本组件模板内；卡片本体样式见 PosterCard.vue scoped。 */
.poster-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 18px;
}
@media (max-width: 768px) {
  .poster-grid {
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 12px;
  }
}
</style>
