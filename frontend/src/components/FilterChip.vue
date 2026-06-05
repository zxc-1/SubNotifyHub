<script setup lang="ts">
// components/FilterChip.vue —— 下拉过滤芯片（最小可用版；P5 admin_dedup 迁移时扩展）
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import Icon from './Icon.vue'

const props = defineProps<{
  label: string
  modelValue: string
  options: { value: string; label: string }[]
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)
const hasValue = computed(() => props.modelValue !== '')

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
  <div
    ref="rootRef"
    class="filter-chip"
    :class="{ 'is-open': open, open, 'has-value': hasValue }"
  >
    <button type="button" class="chip-btn" @click="open = !open">
      <span>{{ label }}：{{ currentLabel() }}</span>
      <Icon name="caret" :size="14" />
    </button>
    <!-- 显隐用 v-if + 纯 CSS 动画；不再用 <Transition>，避免与旧版页面 .popover{display:none}/.filter-chip.open 切换相互作用导致卡在 enter-from(opacity:0) -->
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
  backdrop-filter: blur(12px) saturate(1.3);
  -webkit-backdrop-filter: blur(12px) saturate(1.3);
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

/* 稳健淡入：CSS animation 自行运行/收尾，不依赖 Vue <Transition> 的帧切换；
   reduced-motion 下旧版页面会把 animation 置 none，弹层直接以 opacity:1 呈现。 */
.popover {
  animation: filterchip-pop var(--motion-fast) var(--easing);
}
@keyframes filterchip-pop {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
