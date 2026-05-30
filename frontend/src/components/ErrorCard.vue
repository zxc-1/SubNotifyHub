<script setup lang="ts">
import Icon from './Icon.vue'
import Button from './Button.vue'

defineProps<{
  title?: string
  message: string
  retry?: () => void
}>()
</script>

<template>
  <div class="error-card" role="alert">
    <div class="error-icon"><Icon name="alert" :size="20" /></div>
    <div class="error-body">
      <div class="error-title">{{ title ?? '出错了' }}</div>
      <div class="error-message">{{ message }}</div>
    </div>
    <Button v-if="retry" variant="secondary" size="sm" @click="retry">重试</Button>
  </div>
</template>

<style scoped>
.error-card {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4);
  background: color-mix(in srgb, var(--state-error) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-error) 40%, transparent);
  border-radius: var(--radius-md);
}
.error-icon {
  color: var(--state-error);
}
.error-body {
  flex: 1;
  min-width: 0;
}
.error-title {
  font-size: var(--fs-md);
  font-weight: 500;
  color: var(--text);
}
.error-message {
  font-size: var(--fs-sm);
  color: var(--text-muted);
}
</style>
