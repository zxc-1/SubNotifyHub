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
