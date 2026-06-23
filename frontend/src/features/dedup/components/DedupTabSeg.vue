<script setup lang="ts">
// features/dedup/components/DedupTabSeg.vue —— 去重子页文字 tab（下划线选中态）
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
  <nav class="dedup-tabs" role="tablist" aria-label="媒体管理子页面">
    <router-link v-for="t in TABS" :key="t.key" :to="t.to" custom v-slot="{ navigate }">
      <button
        type="button"
        class="dedup-tab"
        :class="{ on: active === t.key }"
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
  </nav>
</template>

<style scoped>
.dedup-tabs {
  display: inline-flex; align-items: center; gap: 4px;
}
.dedup-tab {
  position: relative; display: inline-flex; align-items: center; gap: 6px;
  border: none; background: transparent; cursor: pointer;
  color: var(--muted); padding: 6px 4px; margin: 0 8px;
  font-size: var(--fs-md); font-weight: 600;
  transition: color var(--motion-fast) var(--easing);
}
.dedup-tab::after {
  content: ''; position: absolute; left: 4px; right: 4px; bottom: -2px;
  height: 2px; border-radius: 2px; background: transparent;
  transition: background var(--motion-fast) var(--easing);
}
.dedup-tab:hover { color: var(--text); }
.dedup-tab.on { color: var(--text); }
.dedup-tab.on::after { background: var(--accent); }
</style>
