<script setup lang="ts">
// features/hotlist/components/PosterRail.vue —— 订阅货架的一排海报（排名角标 · 片名 · 分级评分）
// 桌面按容器宽度算一行放得下几张，放不下时最后一格换成「+N 查看全部」；≤768 改横向滚动、最多 12 张。
// 点海报或「+N」都打开条目抽屉；键盘走「+N」或货架的「更多 → 查看全部条目」。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import type { SnapshotItem } from '../api'
import { ratingInfo } from '../hotlistView'

const props = withDefaults(defineProps<{ items: SnapshotItem[]; kind?: 'movie' | 'tv' | 'book' }>(), { kind: 'movie' })
const emit = defineEmits<{ open: [] }>()

const TILE = 92
const GAP = 12
const MOBILE_MAX = 12
// 测不到宽度（jsdom / 首帧）时按 1440 宽的货架算
const FALLBACK_SLOTS = 12

const rootRef = ref<HTMLElement | null>(null)
const width = ref(0)
const mobile = ref(false)
let ro: ResizeObserver | null = null
let mq: MediaQueryList | null = null
const onMq = (e: MediaQueryListEvent) => (mobile.value = e.matches)

onMounted(() => {
  if (typeof window.matchMedia === 'function') {
    mq = window.matchMedia('(max-width: 768px)')
    mobile.value = mq.matches
    mq.addEventListener?.('change', onMq)
  }
  if (typeof ResizeObserver === 'function' && rootRef.value) {
    ro = new ResizeObserver(([entry]) => (width.value = entry.contentRect.width))
    ro.observe(rootRef.value)
  }
})
onBeforeUnmount(() => {
  ro?.disconnect()
  mq?.removeEventListener?.('change', onMq)
})

const slots = computed(() => {
  if (mobile.value) return MOBILE_MAX
  if (!width.value) return FALLBACK_SLOTS
  return Math.max(2, Math.floor((width.value + GAP) / (TILE + GAP)))
})
const overflow = computed(() => props.items.length > slots.value)
const tiles = computed(() =>
  (overflow.value ? props.items.slice(0, slots.value - 1) : props.items).map((it, i) => ({
    it,
    rank: Number(it.rank) || i + 1,
    rating: ratingInfo(it.rating),
  })),
)
const more = computed(() => props.items.length - tiles.value.length)
</script>

<template>
  <div ref="rootRef" class="hl-rail">
    <div v-for="t in tiles" :key="`${t.rank}-${t.it.title}`" class="hl-rail-item" @click="emit('open')">
      <MediaPoster :src="t.it.cover || null" :alt="t.it.title || ''" :kind="kind" :rank="t.rank" referrer-policy="no-referrer" />
      <div class="hl-rail-title" :title="t.it.title || ''">{{ t.it.title || '—' }}</div>
      <div class="hl-rail-meta">
        <span v-if="t.rating" class="m-rating" :class="t.rating.tone">{{ t.rating.text }}</span>
        <span v-else class="hl-rail-unrated">暂无评分</span>
      </div>
    </div>
    <button v-if="more > 0" type="button" class="hl-rail-more" :aria-label="`查看全部 ${items.length} 个条目`" @click="emit('open')">
      <b class="m-num">+{{ more }}</b>
      <span>查看全部</span>
    </button>
  </div>
</template>

<style scoped>
.hl-rail {
  display: flex;
  gap: 12px;
  min-width: 0;
  overflow: hidden;
}
.hl-rail-item {
  width: 92px;
  flex-shrink: 0;
  cursor: pointer;
}
.hl-rail-item:hover :deep(.m-poster img) {
  transform: scale(1.045);
}
.hl-rail-title {
  margin-top: 7px;
  font-size: var(--fs-sm);
  color: var(--m-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hl-rail-meta {
  margin-top: 1px;
  font-size: var(--fs-xs);
}
.hl-rail-meta .m-rating {
  font-size: var(--fs-xs);
}
.hl-rail-unrated {
  color: var(--m-text-3);
}
.hl-rail-more.hl-rail-more {
  width: 92px;
  aspect-ratio: 2 / 3;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 0;
  border-radius: var(--radius-md);
  border: 1px dashed var(--m-line-2);
  background: none;
  font: inherit;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  cursor: pointer;
  transition: background var(--motion-fast) var(--easing);
}
.hl-rail-more b {
  font-size: 18px;
  font-weight: 600;
  color: var(--m-text);
}
.hl-rail-more:hover {
  background: var(--m-fill-2);
}
.hl-rail-more:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
@media (max-width: 768px) {
  .hl-rail {
    overflow-x: auto;
    scrollbar-width: none;
  }
  .hl-rail::-webkit-scrollbar {
    display: none;
  }
  .hl-rail-item,
  .hl-rail-more.hl-rail-more {
    width: 84px;
  }
}
</style>
