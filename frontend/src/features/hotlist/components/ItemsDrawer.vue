<script setup lang="ts">
// components/ItemsDrawer.vue —— 单订阅最近条目抽屉
// 旧版蓝本：templates/pages/admin_hotlist.html #itemsDrawer + static/admin_hotlist/src/pages/mysubs/itemsDrawer.js
// 外壳统一到 @/components/Drawer.vue（移动端 sheet 模式 = 底部抽屉，≥768px 右侧）；本组件只留条目列表私有内容。

import { computed } from 'vue'
import Drawer from '@/components/Drawer.vue'
import type { Snapshot, SnapshotItem } from '../api'
import { ratingClass, ratingText, relativeTime } from '../utils'

interface Props {
  open: boolean
  title: string
  snapshot?: Snapshot | null
}

const props = withDefaults(defineProps<Props>(), { snapshot: null })
defineEmits<{ close: [] }>()

const items = computed<SnapshotItem[]>(() => props.snapshot?.last_items ?? [])

const meta = computed(() => {
  const snap = props.snapshot
  if (!snap) return ''
  const ts = snap.last_success_ts ? relativeTime(snap.last_success_ts) : '从未'
  const err = snap.last_error_ts ? relativeTime(snap.last_error_ts) : ''
  const parts = [`成功 ${ts}`]
  if (err) parts.push(`错误 ${err}`)
  return parts.join(' · ')
})

function onCoverError(e: Event): void {
  const img = e.target as HTMLImageElement | null
  if (!img) return
  const div = document.createElement('div')
  div.className = 'hl-item-cover'
  img.replaceWith(div)
}
</script>

<template>
  <Drawer
    :open="open"
    :title="title || '最近条目'"
    mobile="sheet"
    :lock-scroll="false"
    @close="$emit('close')"
  >
    <div v-if="meta" class="hl-drawer-meta">{{ meta }}</div>
    <div v-if="!items.length" class="hl-drawer-empty">暂无最近条目</div>
    <div v-for="(item, i) in items" v-else :key="i" class="hl-item">
      <img
        v-if="item.cover"
        class="hl-item-cover"
        :src="item.cover"
        alt=""
        referrerpolicy="no-referrer"
        loading="lazy"
        @error="onCoverError"
      />
      <div v-else class="hl-item-cover" />
      <div class="hl-item-info">
        <div class="hl-item-title" :title="item.title || ''">{{ item.title || '—' }}</div>
        <div class="hl-item-meta">
          <span v-if="item.rank">#{{ item.rank }}</span>
          <span v-if="item.year">{{ item.year }}</span>
          <span
            v-if="Number.isFinite(Number(item.rating)) && Number(item.rating) > 0"
            class="hl-item-rating"
            :class="ratingClass(item.rating)"
          >
            <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <polygon
                points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"
              />
            </svg>
            {{ ratingText(item.rating) }}
          </span>
        </div>
      </div>
      <a
        v-if="item.url"
        :href="item.url"
        target="_blank"
        rel="noopener noreferrer"
        class="hl-item-link"
        >详情</a
      >
    </div>
  </Drawer>
</template>

<style scoped>
/* 抽屉外壳已统一到 @/components/Drawer.vue；此处仅留 hotlist 条目列表私有内容样式。
   slot 内容保留本组件 data-v，命中正常。 */
.hl-drawer-meta {
  font-size: var(--fs-sm);
  color: var(--faint);
  margin: 0 4px 10px;
}
.hl-item {
  display: grid;
  grid-template-columns: 56px 1fr auto;
  gap: 12px;
  align-items: center;
  padding: 10px;
  margin-bottom: 10px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  transition: all var(--motion-fast) var(--easing);
}
.hl-item:hover {
  border-color: var(--border-strong);
  background: rgba(255, 255, 255, 0.05);
}
:root[data-theme='light'] .hl-item {
  background: #fff;
}
.hl-item-cover {
  width: 56px;
  height: 78px;
  border-radius: var(--radius-sm);
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 10%, transparent), color-mix(in srgb, var(--accent-2) 6%, transparent));
  object-fit: cover;
  display: block;
}
.hl-item-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hl-item-title {
  font-size: var(--fs-md);
  font-weight: 500;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hl-item-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.hl-item-rating {
  font-weight: 600;
}
.hl-item-rating.high {
  color: var(--hl-rating-high);
}
.hl-item-rating.mid {
  color: var(--hl-rating-mid);
}
.hl-item-rating.low {
  color: var(--hl-rating-low);
}
.hl-item-link {
  font-size: var(--fs-sm);
  color: var(--accent-text);
  padding: 4px 8px;
  border-radius: var(--radius-sm);
}
.hl-item-link:hover {
  background: color-mix(in srgb, var(--accent) 10%, transparent);
}
.hl-drawer-empty {
  padding: 56px 16px;
  text-align: center;
  color: var(--muted);
  font-size: var(--fs-base);
}
</style>
