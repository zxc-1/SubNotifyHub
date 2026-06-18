<script setup lang="ts">
// components/Button.vue —— 通用按钮
withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | 'danger-ghost'
    size?: 'sm' | 'md' | 'lg'
    disabled?: boolean
    loading?: boolean
    type?: 'button' | 'submit' | 'reset'
    fullWidth?: boolean
  }>(),
  { variant: 'primary', size: 'md', type: 'button' },
)
</script>

<template>
  <button
    :type="type"
    class="btn"
    :class="[`btn-${variant}`, `btn-${size}`, { 'is-loading': loading, 'btn-full': fullWidth }]"
    :disabled="disabled || loading"
    :aria-busy="loading ? 'true' : undefined"
  >
    <span v-if="loading" class="btn-spinner" aria-hidden="true" />
    <slot />
  </button>
</template>

<style scoped>
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: 0 var(--space-4);
  height: 36px;
  border-radius: var(--radius-md);
  font-size: var(--fs-base);
  font-weight: 500;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition:
    background var(--motion-fast) var(--easing),
    transform var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing),
    box-shadow var(--motion-fast) var(--easing);
  white-space: nowrap;
}
.btn-sm {
  height: 28px;
  padding: 0 var(--space-3);
  font-size: var(--fs-sm);
}
.btn-lg {
  height: 44px;
  padding: 0 var(--space-5);
  font-size: var(--fs-md);
}
.btn-full {
  width: 100%;
}
.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.btn:not(:disabled):active {
  transform: translateY(1px);
}

.btn-spinner {
  width: 1em;
  height: 1em;
  border-radius: 50%;
  border: 2px solid currentColor;
  border-top-color: transparent;
  opacity: 0.85;
  animation: btn-spin 0.7s linear infinite;
  flex: none;
}
@keyframes btn-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .btn-spinner {
    animation-duration: 1.4s;
  }
}

.btn-primary {
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  color: var(--text-on-accent);
  border: 1px solid transparent;
  box-shadow: 0 6px 18px var(--accent-glow);
}
.btn-primary:hover:not(:disabled) {
  filter: brightness(1.06);
}

.btn-secondary {
  background: var(--surface-2);
  color: var(--text);
  border: 1px solid var(--border);
}
.btn-secondary:hover:not(:disabled) {
  background: var(--surface-3);
  border-color: var(--border-strong);
}

.btn-ghost {
  background: transparent;
  color: var(--text);
  border: 1px solid transparent;
}
.btn-ghost:hover:not(:disabled) {
  background: var(--surface-1);
}

.btn-danger {
  background: var(--state-error);
  color: #fff;
  border: 1px solid transparent;
}
.btn-danger:hover:not(:disabled) {
  filter: brightness(1.06);
}

.btn-danger-ghost {
  background: transparent;
  color: var(--state-error);
  border: 1px solid color-mix(in srgb, var(--state-error) 40%, transparent);
}
.btn-danger-ghost:hover:not(:disabled) {
  background: color-mix(in srgb, var(--state-error) 12%, transparent);
}
</style>
