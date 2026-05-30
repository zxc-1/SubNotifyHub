<script setup lang="ts">
// components/HotlistMini.vue —— 热榜订阅 Top 3（旧版 .hotlist-mini > .hot-row）
import type { HotlistSubscription } from '../api'

interface Props {
  subscriptions: HotlistSubscription[]
}

defineProps<Props>()
</script>

<template>
  <div class="hotlist-mini">
    <template v-if="subscriptions.length">
      <div v-for="(sub, i) in subscriptions.slice(0, 3)" :key="sub.list_key || i" class="hot-row">
        <span class="hot-num">{{ i + 1 }}</span>
        <span>{{ sub.list_name || sub.list_key || '未命名榜单' }}</span>
        <span class="hot-cnt">{{ sub.item_count || 0 }}部</span>
      </div>
    </template>
    <div v-else class="hot-empty">暂无订阅</div>
  </div>
</template>
