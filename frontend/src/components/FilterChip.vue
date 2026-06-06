<script setup lang="ts">
// components/FilterChip.vue —— 下拉过滤芯片（最小可用版；P5 admin_dedup 迁移时扩展）
import { computed, ref, onMounted, onBeforeUnmount, nextTick } from 'vue'
import Icon from './Icon.vue'

let filterChipIdSeq = 0

const props = defineProps<{
  label: string
  modelValue: string
  options: { value: string; label: string }[]
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)
const buttonRef = ref<HTMLButtonElement | null>(null)
const instanceId = ++filterChipIdSeq
const buttonId = `filter-chip-${instanceId}-button`
const listboxId = `filter-chip-${instanceId}-listbox`
const hasValue = computed(() => props.modelValue !== '')

function onDocClick(e: MouseEvent): void {
  if (!rootRef.value) return
  if (!rootRef.value.contains(e.target as Node)) open.value = false
}
onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

function pick(v: string): void {
  emit('update:modelValue', v)
  closeMenu({ focusButton: true })
}

function currentLabel(): string {
  return props.options.find((o) => o.value === props.modelValue)?.label ?? '全部'
}

function selectedIndex(): number {
  const index = props.options.findIndex((o) => o.value === props.modelValue)
  return index >= 0 ? index : 0
}

async function focusOption(index: number): Promise<void> {
  await nextTick()
  const items = rootRef.value?.querySelectorAll<HTMLButtonElement>('.popover-item')
  if (!items?.length) return
  const nextIndex = (index + items.length) % items.length
  items[nextIndex]?.focus()
}

function openMenu(focusIndex = selectedIndex()): void {
  open.value = true
  void focusOption(focusIndex)
}

function closeMenu(opts: { focusButton?: boolean } = {}): void {
  open.value = false
  if (opts.focusButton) {
    void nextTick(() => buttonRef.value?.focus())
  }
}

function toggleMenu(): void {
  if (open.value) {
    closeMenu()
    return
  }
  openMenu()
}

function activeItemIndex(): number {
  const items = Array.from(rootRef.value?.querySelectorAll<HTMLButtonElement>('.popover-item') ?? [])
  const index = items.indexOf(document.activeElement as HTMLButtonElement)
  return index >= 0 ? index : selectedIndex()
}

function onButtonKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape') {
    closeMenu()
    return
  }
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    openMenu(selectedIndex())
    return
  }
  if (e.key === 'ArrowUp') {
    e.preventDefault()
    openMenu(props.options.length - 1)
    return
  }
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    toggleMenu()
  }
}

function onListKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape') {
    e.preventDefault()
    closeMenu({ focusButton: true })
    return
  }
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    void focusOption(activeItemIndex() + 1)
    return
  }
  if (e.key === 'ArrowUp') {
    e.preventDefault()
    void focusOption(activeItemIndex() - 1)
    return
  }
  if (e.key === 'Enter' || e.key === ' ') {
    const active = document.activeElement as HTMLButtonElement | null
    const value = active?.dataset.value
    if (value !== undefined) {
      e.preventDefault()
      pick(value)
    }
  }
}
</script>

<template>
  <div
    ref="rootRef"
    class="filter-chip"
    :class="{ 'is-open': open, open, 'has-value': hasValue }"
  >
    <button
      :id="buttonId"
      ref="buttonRef"
      type="button"
      class="chip-btn"
      aria-haspopup="listbox"
      :aria-expanded="open"
      :aria-controls="listboxId"
      @click="toggleMenu"
      @keydown="onButtonKeydown"
    >
      <span>{{ label }}：{{ currentLabel() }}</span>
      <Icon name="caret" :size="14" />
    </button>
    <!-- 显隐用 v-if + 纯 CSS 动画；不再用 <Transition>，避免与旧版页面 .popover{display:none}/.filter-chip.open 切换相互作用导致卡在 enter-from(opacity:0) -->
    <div
      v-if="open"
      :id="listboxId"
      class="popover"
      role="listbox"
      :aria-labelledby="buttonId"
      @keydown="onListKeydown"
    >
      <button
        v-for="o in options"
        :key="o.value"
        type="button"
        class="popover-item"
        :class="{ active: o.value === modelValue }"
        role="option"
        :aria-selected="o.value === modelValue"
        :data-value="o.value"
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
