<script setup lang="ts">
// components/IconButton.vue —— 仅图标的按钮
import Icon from './Icon.vue'

withDefaults(
  defineProps<{
    icon: string
    title?: string
    ariaLabel?: string
    size?: number
    disabled?: boolean
  }>(),
  { size: 18 },
)
</script>

<template>
  <button
    class="icon-btn"
    type="button"
    :title="title"
    :aria-label="ariaLabel ?? title"
    :disabled="disabled"
  >
    <Icon :name="icon" :size="size" />
  </button>
</template>

<style scoped>
.icon-btn {
  width: 36px;
  height: 36px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-muted);
  border: 1px solid transparent;
  transition:
    background var(--motion-fast) var(--easing),
    color var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.icon-btn:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--border);
}
.icon-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
</style>
