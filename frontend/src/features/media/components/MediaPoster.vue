<script setup lang="ts">
// features/media/components/MediaPoster.vue —— 统一 2:3 海报（懒加载、加载失败降级为类型图标占位）
import { ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'

const props = withDefaults(
  defineProps<{
    src?: string | null
    alt?: string
    /** 占位图标：电影 / 剧集 / 图书 */
    kind?: 'movie' | 'tv' | 'book'
    /** 榜单排名角标；前三名用亮色 */
    rank?: number | null
    /** 豆瓣封面带 Referer 会被拒（防盗链），热榜海报传 no-referrer */
    referrerPolicy?: 'no-referrer'
  }>(),
  { src: null, alt: '', kind: 'movie', rank: null, referrerPolicy: undefined },
)

const ICON = { movie: 'film', tv: 'tv', book: 'book' } as const

const failed = ref(false)
watch(
  () => props.src,
  () => {
    failed.value = false
  },
)
</script>

<template>
  <div class="m-poster" :class="{ 'is-empty': !src || failed }">
    <span v-if="rank" class="m-poster-rank" :class="{ 'is-top': rank <= 3 }">{{ rank }}</span>
    <img v-if="src && !failed" :src="src" :alt="alt" :referrerpolicy="referrerPolicy" loading="lazy" decoding="async" @error="failed = true" />
    <Icon v-else :name="ICON[kind]" :size="26" :stroke-width="1.6" />
  </div>
</template>

<style scoped>
.m-poster.is-empty :deep(svg) {
  opacity: 0.4;
}
.m-poster-rank {
  position: absolute;
  left: 6px;
  top: 6px;
  z-index: 1;
  min-width: 22px;
  height: 20px;
  padding: 0 6px;
  border-radius: 6px;
  display: grid;
  place-items: center;
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--m-text);
  background: var(--m-rank-bg);
  border: 1px solid var(--m-line-2);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.m-poster-rank.is-top {
  color: var(--m-rank-top-fg);
  background: var(--m-rank-top-bg);
  border-color: transparent;
}
</style>
