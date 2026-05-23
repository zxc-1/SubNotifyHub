<script setup lang="ts">
// components/FilterChip.vue —— 下拉过滤芯片（最小可用版；P5 admin_dedup 迁移时扩展）
import { ref, onMounted, onBeforeUnmount } from 'vue'
import Icon from './Icon.vue'

const props = defineProps<{
  label: string
  modelValue: string
  options: { value: string; label: string }[]
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)

function onDocClick(e: MouseEvent): void {
  if (!rootRef.value) return
  if (!rootRef.value.contains(e.target as Node)) open.value = false
}
onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

function pick(v: string): void {
  emit('update:modelValue', v)
  open.value = false
}

function currentLabel(): string {
  return props.options.find((o) => o.value === props.modelValue)?.label ?? '全部'
}
</script>

<template>
  <div ref="rootRef" class="filter-chip" :class="{ 'is-open': open }">
    <button type="button" class="chip-btn" @click="open = !open">
      <span>{{ label }}：{{ currentLabel() }}</span>
      <Icon name="caret" :size="14" />
    </button>
    <Transition name="popover">
      <div v-if="open" class="popover" role="listbox">
        <button
          v-for="o in options"
          :key="o.value"
          type="button"
          class="popover-item"
          :class="{ active: o.value === modelValue }"
          role="option"
          :aria-selected="o.value === modelValue"
          @click="pick(o.value)"
        >
          {{ o.label }}
        </button>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.filter-chip {
  position: relative;
}
.chip-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 32px;
  padding: 0 var(--space-3);
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--text);
}
.chip-btn:hover,
.is-open .chip-btn {
  background: var(--surface-2);
  border-color: var(--border-strong);
}
.popover {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  min-width: 140px;
  background: var(--glass-bg-strong);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
  padding: var(--space-1);
  z-index: var(--z-popover);
}
.popover-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text);
}
.popover-item:hover,
.popover-item.active {
  background: var(--surface-2);
}
.popover-item.active {
  color: var(--accent);
}

.popover-enter-active,
.popover-leave-active {
  transition: all var(--motion-fast) var(--easing);
}
.popover-enter-from,
.popover-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
</style>
