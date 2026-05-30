<script setup lang="ts">
// components/RangeSwitch.vue —— 时间范围 segmented control
defineProps<{
  modelValue: string
  options: { value: string; label: string }[]
}>()
defineEmits<{ 'update:modelValue': [value: string] }>()
</script>

<template>
  <div class="range-switch" role="tablist">
    <button
      v-for="opt in options"
      :key="opt.value"
      type="button"
      class="range-item"
      :class="{ active: opt.value === modelValue }"
      role="tab"
      :aria-selected="opt.value === modelValue"
      @click="$emit('update:modelValue', opt.value)"
    >
      {{ opt.label }}
    </button>
  </div>
</template>

<style scoped>
.range-switch {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}
.range-item {
  padding: 4px var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-muted);
  transition: all var(--motion-fast) var(--easing);
}
.range-item:hover {
  color: var(--text);
}
.range-item.active {
  background: var(--surface-3);
  color: var(--text-strong);
}
</style>
