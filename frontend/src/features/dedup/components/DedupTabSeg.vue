<script setup lang="ts">
// features/dedup/components/DedupTabSeg.vue —— 3 个 dedup 子页共享的 tab 浮岛
// 旧版蓝本：templates/pages/admin_dedup.html .tab-seg-wrap > .tab-seg > 3 button.tab-seg-btn

import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Icon from '@/components/Icon.vue'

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
          <Icon v-if="t.key === 'duplicates'" name="layers" :size="14" />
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
          <Icon v-else name="settings" :size="14" />
          {{ t.label }}
        </button>
      </router-link>
    </div>
  </div>
</template>
