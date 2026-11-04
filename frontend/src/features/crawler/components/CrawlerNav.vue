<script setup lang="ts">
// features/crawler/components/CrawlerNav.vue —— NSFW 区头：海报墙 / 抓取任务文字 tab + 右侧动作。
// 与「媒体管理」MediaNav 同形（文字 + accent 下划线），取代旧的「任务 / 海报墙」互跳按钮。
// 页面标题保留为视觉隐藏的 h1（读屏与路由校验依赖）；#btnGotoWall / #btnGotoTasks 供 e2e 定位。

defineProps<{
  active: 'wall' | 'tasks'
  title: string
}>()
</script>

<template>
  <div class="cn-head">
    <h1 class="sr-only">{{ title }}</h1>
    <nav class="cn-tabs" aria-label="NSFW">
      <router-link
        id="btnGotoWall"
        to="/admin/crawler"
        class="cn-tab"
        :class="{ on: active === 'wall' }"
        :aria-current="active === 'wall' ? 'page' : undefined"
      >
        海报墙
      </router-link>
      <router-link
        id="btnGotoTasks"
        to="/admin/crawler/tasks"
        class="cn-tab"
        :class="{ on: active === 'tasks' }"
        :aria-current="active === 'tasks' ? 'page' : undefined"
      >
        抓取任务
      </router-link>
    </nav>
    <div class="cn-actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.cn-head {
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: 40px;
}
.cn-tabs {
  display: flex;
  gap: 4px;
}
.cn-tab {
  position: relative;
  padding: 6px 4px;
  margin: 0 8px;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.2px;
  color: var(--muted);
  text-decoration: none;
  transition: color var(--motion-fast) var(--easing);
}
.cn-tab:first-child {
  margin-left: 4px;
}
.cn-tab::after {
  content: '';
  position: absolute;
  left: 4px;
  right: 4px;
  bottom: -2px;
  height: 2px;
  border-radius: 2px;
  background: transparent;
  transition: background var(--motion-fast) var(--easing);
}
.cn-tab:hover,
.cn-tab.on {
  color: var(--text);
}
.cn-tab.on::after {
  background: var(--accent);
}
.cn-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
/* 页面传入的动作：计数文字 + 无边框图标按钮 */
.cn-actions :slotted(.nav-count) {
  margin-right: 8px;
  font-size: var(--fs-base);
  color: var(--muted);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.cn-actions :slotted(.nav-count b) {
  color: var(--text);
  font-weight: 600;
}
.cn-actions :slotted(.nav-icon) {
  width: 36px;
  height: 36px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  color: var(--muted);
  background: transparent;
  border: 1px solid transparent;
  cursor: pointer;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.cn-actions :slotted(.nav-icon:hover) {
  color: var(--text);
  background: var(--surface-2);
  border-color: var(--border);
}
.cn-actions :slotted(.nav-icon.is-busy svg) {
  animation: spin 0.9s linear infinite;
}
@media (max-width: 767px) {
  .cn-head {
    gap: 8px;
  }
  .cn-tab {
    margin: 0 6px;
    font-size: 14px;
  }
  .cn-actions :slotted(.nav-count) {
    display: none;
  }
  .cn-actions :slotted(.nav-btn-label) {
    display: none;
  }
}
</style>
