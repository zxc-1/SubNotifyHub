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

<style scoped>
/* 热门榜单 mini 私有样式（从 dashboard.css 迁入，去 .legacy-page-dashboard 前缀）。
   .hot-row/.hot-cnt 原与 DashboardPage 的 .push-row/.push-ago 等跨组件逗号共组，
   迁移时拆组、共享声明体复制进本块（HotlistMini 是 DashboardPage 子组件，scoped data-v 不互通）。
   全局 dashboard.css 保留 .upcoming-row/.watching-row/.push-row 等 DashboardPage 侧成员。 */
.hot-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-base);
}
.hot-row:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}
.hot-num {
  width: 20px;
  height: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  border-radius: 6px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: var(--text-on-accent);
  font-size: var(--fs-sm);
  font-weight: 700;
}
.hot-cnt {
  font-size: var(--fs-base);
  color: var(--muted);
  margin-left: auto;
}
</style>
