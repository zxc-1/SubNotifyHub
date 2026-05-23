<script setup lang="ts">
// components/TopBar.vue —— 全局顶栏：brand + cmd-bar + sync + theme + user
import { useCmdPalette } from '@/composables/useCmdPalette'
import Icon from './Icon.vue'
import SyncPill from './SyncPill.vue'
import ThemeToggle from './ThemeToggle.vue'
import UserMenu from './UserMenu.vue'

const cmd = useCmdPalette()
</script>

<template>
  <header class="topbar" role="banner">
    <div class="topbar-inner">
      <router-link to="/dashboard" class="brand" aria-label="返回首页">
        <span class="brand-dot" aria-hidden="true" />
        <span class="brand-text">SubNotifyHub</span>
      </router-link>

      <button class="cmd-bar" type="button" aria-label="搜索或跳转 (⌘K)" @click="cmd.open">
        <Icon name="search" :size="16" />
        <span class="cmd-bar-text">搜索 / 跳转 / 命令</span>
        <span class="kbd-hint">⌘K</span>
      </button>

      <SyncPill />

      <div class="topbar-actions">
        <ThemeToggle />
        <span class="actions-divider" aria-hidden="true" />
        <UserMenu />
      </div>
    </div>
  </header>
</template>

<style scoped>
.topbar {
  position: sticky;
  top: 0;
  z-index: var(--z-topbar);
  padding: var(--space-3) var(--space-4);
}
.topbar-inner {
  max-width: 1600px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: var(--space-4);
  height: 52px;
  padding: 0 var(--space-4);
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur));
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-weight: 600;
  letter-spacing: 0.04em;
}
.brand-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent);
}
.cmd-bar {
  flex: 1;
  display: inline-flex;
  align-items: center;
  gap: var(--space-3);
  height: 32px;
  padding: 0 var(--space-3);
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--text-muted);
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
  max-width: 520px;
}
.cmd-bar:hover {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--border-strong);
}
.cmd-bar-text {
  flex: 1;
  text-align: left;
}
.kbd-hint {
  font-size: var(--fs-xs);
  padding: 2px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text-faint);
}
.topbar-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.actions-divider {
  width: 1px;
  height: 18px;
  background: var(--divider);
}

@media (max-width: 768px) {
  .cmd-bar-text,
  .kbd-hint {
    display: none;
  }
  .brand-text {
    display: none;
  }
}
</style>
