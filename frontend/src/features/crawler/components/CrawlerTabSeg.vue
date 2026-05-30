<script setup lang="ts">
// features/crawler/components/CrawlerTabSeg.vue —— 海报墙 / 任务 tab 切换
// 旧版蓝本：templates/pages/admin_crawler.html .topnav > .topnav-btn[data-tab]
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
  <nav class="topnav" aria-label="Crawler 子页面">
    <router-link
      v-for="t in TABS"
      :key="t.key"
      :to="t.to"
      custom
      v-slot="{ navigate }"
    >
      <button
        type="button"
        class="topnav-btn"
        :class="{ active: active === t.key }"
        :data-tab="t.key"
        @click="navigate"
      >{{ t.label }}</button>
    </router-link>
  </nav>
</template>
