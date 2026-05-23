<script setup lang="ts">
// components/SideNav.vue —— 左侧主导航
import Icon from './Icon.vue'

const items = [
  { to: '/dashboard', icon: 'home', label: '总览' },
  { to: '/admin/hotlist', icon: 'search', label: '订阅' },
  { to: '/admin/dedup', icon: 'check', label: '去重' },
  { to: '/admin/crawler', icon: 'refresh', label: '海报' },
  { to: '/admin/config', icon: 'settings', label: '配置' },
] as const
</script>

<template>
  <nav class="side-nav" aria-label="主导航">
    <router-link
      v-for="it in items"
      :key="it.to"
      :to="it.to"
      class="nav-item"
      active-class="active"
    >
      <Icon :name="it.icon" :size="18" />
      <span class="nav-label">{{ it.label }}</span>
    </router-link>
  </nav>
</template>

<style scoped>
.side-nav {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  background: var(--glass-bg);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  min-width: 200px;
  position: sticky;
  top: 76px;
  align-self: flex-start;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--fs-base);
  color: var(--text-muted);
  transition: all var(--motion-fast) var(--easing);
}
.nav-item:hover {
  background: var(--surface-2);
  color: var(--text);
}
.nav-item.active {
  background: linear-gradient(
    135deg,
    color-mix(in srgb, var(--accent) 18%, transparent),
    color-mix(in srgb, var(--accent-2) 12%, transparent)
  );
  color: var(--text-strong);
  font-weight: 500;
}

@media (max-width: 1024px) {
  .side-nav {
    flex-direction: row;
    overflow-x: auto;
    min-width: 0;
    position: static;
  }
  .nav-item {
    flex-shrink: 0;
  }
}
@media (max-width: 640px) {
  .nav-label {
    display: none;
  }
}
</style>
