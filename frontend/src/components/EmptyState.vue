<script setup lang="ts">
// components/EmptyState.vue —— 空态
import Icon from './Icon.vue'

withDefaults(
  defineProps<{
    title?: string
    description?: string
    icon?: string
  }>(),
  { title: '暂无数据', icon: 'search' },
)
</script>

<template>
  <div class="empty-state">
    <div class="empty-icon"><Icon :name="icon" :size="24" /></div>
    <div class="empty-title">{{ title }}</div>
    <div v-if="description" class="empty-desc">{{ description }}</div>
    <div v-if="$slots.default" class="empty-actions">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-8) var(--space-4);
  color: var(--text-muted);
  text-align: center;
}
.empty-icon {
  position: relative;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: var(--surface-2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--accent-text, var(--accent));
}
/* accent 渐变描边光环：用 mask 只保留 1.5px 边环，图标本体不受影响 */
.empty-icon::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  padding: 1.5px;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  opacity: 0.6;
}
/* 柔和外发光 */
.empty-icon::after {
  content: '';
  position: absolute;
  inset: -6px;
  border-radius: inherit;
  background: radial-gradient(circle, var(--accent-glow, transparent) 0%, transparent 70%);
  opacity: 0.5;
  z-index: -1;
}
.empty-title {
  font-size: var(--fs-md);
  color: var(--text);
  font-weight: 500;
}
.empty-desc {
  font-size: var(--fs-sm);
  color: var(--text-faint);
  max-width: 360px;
}
.empty-actions {
  margin-top: var(--space-2);
}
</style>
