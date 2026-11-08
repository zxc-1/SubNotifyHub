<script setup lang="ts">
// features/hotlist/components/ItemsDrawer.vue —— 订阅条目抽屉：海报虚化横幅 + 4 列海报网格
// 条目是最近一次成功抓取的快照（扫描窗口内的前 N 名），不是榜单全量；有链接的条目整格点开豆瓣。
import { computed } from 'vue'
import Drawer from '@/components/Drawer.vue'
import Icon from '@/components/Icon.vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import type { Snapshot } from '../api'
import { relativeTime } from '../utils'
import { FETCH_STATE, fetchState, listKind, posterKind, ratingInfo } from '../hotlistView'

const props = withDefaults(defineProps<{ open: boolean; title: string; listKey?: string | null; snapshot?: Snapshot | null }>(), {
  listKey: null,
  snapshot: null,
})
defineEmits<{ close: [] }>()

const key = computed(() => props.listKey || props.snapshot?.list_key || '')
const kind = computed(() => listKind(key.value))
const state = computed(() => FETCH_STATE[fetchState(props.snapshot)])
const items = computed(() =>
  (props.snapshot?.last_items ?? []).map((it, i) => ({ it, rank: Number(it.rank) || i + 1, rating: ratingInfo(it.rating) })),
)
const heroBg = computed(() => items.value.find((x) => x.it.cover)?.it.cover || null)
const updated = computed(() => (props.snapshot?.last_success_ts ? `更新于 ${relativeTime(props.snapshot.last_success_ts)}` : '尚未抓取'))
</script>

<template>
  <Drawer :open="open" width="720px" mobile="fullscreen" :lock-scroll="false" @close="$emit('close')">
    <template #hero="{ titleId }">
      <div class="hl-dhero" :class="{ 'has-bg': heroBg }">
        <img v-if="heroBg" class="hl-dhero-bg" :src="heroBg" alt="" aria-hidden="true" referrerpolicy="no-referrer" />
        <span class="hl-dhero-kind" aria-hidden="true"><Icon :name="kind.icon" :size="24" /></span>
        <div class="hl-dhero-text">
          <h2 :id="titleId">{{ title || '最近条目' }}</h2>
          <p>
            <span class="m-status" :class="state.tone">{{ state.text }}</span>
            <span>{{ kind.label }}</span>
            <span v-if="items.length">最近一次抓到前 {{ items.length }} 名</span>
            <span>{{ updated }}</span>
          </p>
        </div>
      </div>
    </template>

    <p v-if="!items.length" class="hl-dempty">还没有条目。抓取成功后，这里显示榜单上的影片。</p>
    <ol v-else class="hl-dgrid">
      <li v-for="x in items" :key="`${x.rank}-${x.it.title}`">
        <component
          :is="x.it.url ? 'a' : 'div'"
          class="hl-ditem"
          :href="x.it.url || undefined"
          :target="x.it.url ? '_blank' : undefined"
          :rel="x.it.url ? 'noopener noreferrer' : undefined"
          :title="x.it.url ? `在豆瓣打开「${x.it.title || ''}」` : undefined"
        >
          <MediaPoster :src="x.it.cover || null" :alt="x.it.title || ''" :kind="posterKind(key)" :rank="x.rank" referrer-policy="no-referrer" />
          <span class="hl-ditem-title">{{ x.it.title || '—' }}</span>
          <span class="hl-ditem-meta">
            <span v-if="x.rating" class="m-rating" :class="x.rating.tone">{{ x.rating.text }}</span>
            <span v-else class="hl-unrated">暂无评分</span>
            <span v-if="x.it.url" class="hl-ext">豆瓣<Icon name="external" :size="11" /></span>
          </span>
        </component>
      </li>
    </ol>
  </Drawer>
</template>

<style scoped>
.hl-dhero {
  position: relative;
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 26px 56px 22px 24px;
  overflow: hidden;
  isolation: isolate;
}
.hl-dhero-bg {
  position: absolute;
  inset: -40px;
  z-index: -2;
  width: calc(100% + 80px);
  height: calc(100% + 80px);
  /* 全局 img 有 max-width: 100%，不解开右边会缺一条 */
  max-width: none;
  object-fit: cover;
  filter: blur(36px) saturate(1.1) brightness(0.55);
}
.hl-dhero.has-bg::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: -1;
  background: linear-gradient(180deg, color-mix(in srgb, var(--bg) 20%, transparent), color-mix(in srgb, var(--bg) 90%, transparent));
}
.hl-dhero-kind {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: 16px;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line-2);
}
.hl-dhero-text {
  min-width: 0;
}
.hl-dhero-text h2 {
  font-size: 22px;
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.02em;
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.hl-dhero-text p {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 14px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.hl-dempty {
  padding: 40px 0;
  text-align: center;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.hl-dgrid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 18px 14px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.hl-ditem {
  display: block;
  color: inherit;
  text-decoration: none;
  border-radius: var(--radius-md);
}
a.hl-ditem:hover :deep(.m-poster img) {
  transform: scale(1.045);
}
a.hl-ditem:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
.hl-ditem-title {
  display: block;
  margin-top: 8px;
  font-size: var(--fs-base);
  color: var(--m-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hl-ditem-meta {
  margin-top: 2px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: var(--fs-xs);
}
.hl-unrated {
  color: var(--m-text-3);
}
.hl-ext {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--m-text-3);
  opacity: 0;
  transition: opacity var(--motion-fast) var(--easing);
}
a.hl-ditem:hover .hl-ext,
a.hl-ditem:focus-visible .hl-ext {
  opacity: 1;
}
@media (hover: none) {
  .hl-ext {
    opacity: 1;
  }
}
@media (max-width: 768px) {
  .hl-dhero {
    padding: 22px 52px 18px 18px;
    gap: 14px;
  }
  .hl-dhero-kind {
    width: 46px;
    height: 46px;
    border-radius: 13px;
  }
  .hl-dhero-text h2 {
    font-size: 19px;
  }
  .hl-dgrid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px 10px;
  }
}
</style>
