<script setup lang="ts">
// components/StatusPill.vue —— 状态标签
defineProps<{
  status: 'ok' | 'warn' | 'err' | 'idle' | 'info'
  label: string
}>()
</script>

<template>
  <span class="status-pill" :class="`is-${status}`">
    <span class="status-dot" />
    <span>{{ label }}</span>
  </span>
</template>

<style scoped>
.status-pill {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: 2px var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--surface-2);
  color: var(--text-muted);
  font-size: var(--fs-xs);
  border: 1px solid var(--border);
}
.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--state-idle);
}
.is-ok {
  color: var(--state-success);
  border-color: color-mix(in srgb, var(--state-success) 30%, transparent);
}
.is-ok .status-dot {
  background: var(--state-success);
}
.is-warn {
  color: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 30%, transparent);
}
.is-warn .status-dot {
  background: var(--state-warning);
}
.is-err {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 30%, transparent);
}
.is-err .status-dot {
  background: var(--state-error);
}
.is-info {
  color: var(--state-info);
  border-color: color-mix(in srgb, var(--state-info) 30%, transparent);
}
.is-info .status-dot {
  background: var(--state-info);
}
</style>
