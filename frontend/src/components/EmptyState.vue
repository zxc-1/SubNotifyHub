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
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: var(--surface-2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--text-faint);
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
