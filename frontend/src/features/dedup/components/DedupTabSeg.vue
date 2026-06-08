<script setup lang="ts">
// features/dedup/components/DedupTabSeg.vue —— 3 个 dedup 子页共享的 tab 浮岛
// 旧版蓝本：templates/pages/admin_dedup.html .tab-seg-wrap > .tab-seg > 3 button.tab-seg-btn

import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()

const TABS = [
  { key: 'duplicates', to: '/admin/dedup', label: '重复清理', controls: 'page-duplicates' },
  { key: 'monitor', to: '/admin/dedup/monitor', label: '入库监控', controls: 'page-monitor' },
  { key: 'settings', to: '/admin/dedup/settings', label: '设置', controls: 'page-settings' },
] as const

type TabKey = (typeof TABS)[number]['key']

const active = computed<TabKey>(() => {
  if (route.path.startsWith('/admin/dedup/monitor')) return 'monitor'
  if (route.path.startsWith('/admin/dedup/settings')) return 'settings'
  return 'duplicates'
})
</script>

<template>
  <div class="tab-seg-wrap">
    <div class="tab-seg" role="tablist" aria-label="媒体管理子页面">
      <router-link v-for="t in TABS" :key="t.key" :to="t.to" custom v-slot="{ navigate }">
        <button
          type="button"
          class="tab-seg-btn"
          role="tab"
          :data-tab="t.key"
          :aria-selected="active === t.key ? 'true' : 'false'"
          :aria-controls="t.controls"
          @click="navigate"
        >
          <svg
            v-if="t.key === 'duplicates'"
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <polygon points="12 2 2 7 12 12 22 7 12 2" />
            <polyline points="2 17 12 22 22 17" />
            <polyline points="2 12 12 17 22 12" />
          </svg>
          <svg
            v-else-if="t.key === 'monitor'"
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
          </svg>
          <svg
            v-else
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="3" />
            <path
              d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"
            />
          </svg>
          {{ t.label }}
        </button>
      </router-link>
    </div>
  </div>
</template>
