<script setup lang="ts">
// features/crawler/components/PosterGrid.vue —— 海报网格（空态 / 分页由 WallPage 负责）
// skeleton 时渲染占位卡：占位不带 .poster-card，避免被当成真实海报计数（e2e 按 .poster-card 数卡）。

import { storeToRefs } from 'pinia'
import PosterCard from './PosterCard.vue'
import { useCrawlerStore } from '../store'
import type { Poster } from '../api'

withDefaults(defineProps<{ skeleton?: boolean }>(), { skeleton: false })

const store = useCrawlerStore()
const { pagedPosters } = storeToRefs(store)

const emit = defineEmits<{
  open: [id: Poster['id']]
  deliver: [id: Poster['id']]
}>()

// 两行占位：1400 宽 7 列，窄屏自动折成更多行
const SKELETON_COUNT = 14
</script>

<template>
  <section class="poster-grid" id="posterGrid" aria-label="海报" :aria-busy="skeleton ? 'true' : 'false'">
    <template v-if="skeleton">
      <div v-for="i in SKELETON_COUNT" :key="i" class="poster-skel" aria-hidden="true">
        <div class="poster-skel-frame"></div>
        <div class="poster-skel-line" style="width: 62%"></div>
        <div class="poster-skel-line" style="width: 92%"></div>
      </div>
    </template>
    <template v-else>
      <PosterCard
        v-for="p in pagedPosters"
        :key="p.id"
        :poster="p"
        @open="emit('open', $event)"
        @deliver="emit('deliver', $event)"
      />
    </template>
  </section>
</template>

<style scoped>
/* 2:3 与后端 cover 代理裁切一致；1400 宽 7 列（158px 起），信息在图下 */
.poster-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(158px, 1fr));
  gap: 28px 18px;
}
.poster-skel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.poster-skel-frame {
  aspect-ratio: 2 / 3;
  border-radius: 10px;
  margin-bottom: 2px;
  background: linear-gradient(100deg, var(--surface-1) 30%, var(--surface-3) 50%, var(--surface-1) 70%);
  background-size: 200% 100%;
  animation: posterSkel 1.4s linear infinite;
}
.poster-skel-line {
  height: 10px;
  border-radius: 4px;
  background: var(--surface-2);
}
@keyframes posterSkel {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}
@media (max-width: 767px) {
  .poster-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 18px 10px;
  }
}
</style>
