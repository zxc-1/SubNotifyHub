<script setup lang="ts">
// components/ItemsDrawer.vue —— 单订阅最近条目抽屉
// 旧版蓝本：templates/pages/admin_hotlist.html #itemsDrawer + static/admin_hotlist/src/pages/mysubs/itemsDrawer.js
// 区块：hl-drawer.open > hl-drawer-header(title + modal-close) + hl-drawer-body > hl-drawer-meta + hl-item * N (cover/info/title/meta/rating/link)

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useDialogA11y } from '@/composables/useDialogA11y'
import type { Snapshot, SnapshotItem } from '../api'
import { ratingClass, ratingText, relativeTime } from '../utils'

interface Props {
  open: boolean
  title: string
  snapshot?: Snapshot | null
}

const props = withDefaults(defineProps<Props>(), { snapshot: null })
const emit = defineEmits<{ close: [] }>()

const drawerRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => props.open,
  container: drawerRef,
  onClose: () => emit('close'),
  lockScroll: false,
})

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

watch(
  () => props.open,
  (v) => {
    if (typeof document !== 'undefined') {
      document.body.classList.toggle('drawer-open', !!v)
    }
  },
)

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.body.classList.remove('drawer-open')
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="legacy-page legacy-page-hotlist">
      <aside
        ref="drawerRef"
        class="hl-drawer open"
        id="itemsDrawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="itemsDrawerTitle"
        tabindex="-1"
      >
        <div class="hl-drawer-header">
          <h2 id="itemsDrawerTitle" class="hl-drawer-title">{{ title || '最近条目' }}</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="emit('close')">
            &times;
          </button>
        </div>
        <div class="hl-drawer-body">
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
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
/* 单订阅最近条目抽屉私有样式（原 hotlist.css drawer 段 + responsive ≥768px 右侧抽屉布局迁入，去 .legacy-page-hotlist 前缀）。
   组件 Teleport 自带 .legacy-page-hotlist 根，token / 变量（--hl-drawer-w 等）继承正常。
   留全局：.modal-close 共享原子；玻璃态横切层（backdrop-filter / prefers-reduced-transparency）仍在 hotlist.css。 */
.hl-drawer {
  position: fixed;
  top: auto;
  right: 0;
  left: 0;
  bottom: 0;
  width: auto;
  max-width: none;
  height: 80vh;
  background: var(--glass-bg-strong);
  border-top: 1px solid var(--border-strong);
  border-radius: 18px 18px 0 0;
  box-shadow: var(--shadow-lg);
  z-index: var(--z-drawer);
  transform: translateY(100%);
  transition: transform 260ms var(--easing);
  display: flex;
  flex-direction: column;
}
.hl-drawer.open {
  transform: translateY(0);
}
.hl-drawer-header {
  padding: 18px 22px;
  border-bottom: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}
.hl-drawer-title {
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  min-width: 0;
}
.hl-drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.hl-drawer-meta {
  font-size: var(--fs-sm);
  color: var(--faint);
  margin: -4px 4px 6px;
}
/* —— Drawer 内条目项 —— */
.hl-item {
  display: grid;
  grid-template-columns: 56px 1fr auto;
  gap: 12px;
  align-items: center;
  padding: 10px;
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
/* ≥768px：切回右侧竖直抽屉（原 responsive 段 ≥768 块迁入；backdrop-filter 玻璃态横切留全局）。 */
@media (min-width: 768px) {
  .hl-drawer {
    top: 0;
    right: 0;
    left: auto;
    bottom: auto;
    height: 100dvh;
    width: var(--hl-drawer-w);
    max-width: 92vw;
    border-top: none;
    border-left: 1px solid var(--border-strong);
    border-radius: 0;
    transform: translateX(100%);
  }
  .hl-drawer.open {
    transform: translateX(0);
  }
}
</style>
