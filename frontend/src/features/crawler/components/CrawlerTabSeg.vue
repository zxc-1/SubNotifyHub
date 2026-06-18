<script setup lang="ts">
// features/crawler/components/CrawlerTabSeg.vue —— 海报墙 / 任务 子页签
// 独立 .crawler-subnav 命名空间，避免复用旧 SSR 页面 .topbar > .topnav 的样式
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()

const TABS = [
  { key: 'wall', to: '/admin/crawler', label: '海报墙' },
  { key: 'tasks', to: '/admin/crawler/tasks', label: '任务' },
] as const

type TabKey = (typeof TABS)[number]['key']

const active = computed<TabKey>(() => {
  if (route.path.startsWith('/admin/crawler/tasks')) return 'tasks'
  return 'wall'
})
</script>

<template>
  <nav class="crawler-subnav" aria-label="Crawler 子页面">
    <div class="crawler-subnav-tabs">
      <router-link v-for="t in TABS" :key="t.key" :to="t.to" custom v-slot="{ navigate }">
        <button
          type="button"
          class="crawler-subnav-btn"
          :class="{ active: active === t.key }"
          :data-tab="t.key"
          :aria-current="active === t.key ? 'page' : undefined"
          @click="navigate"
        >
          {{ t.label }}
        </button>
      </router-link>
    </div>
    <div class="crawler-subnav-actions">
      <slot name="actions" />
    </div>
  </nav>
</template>
