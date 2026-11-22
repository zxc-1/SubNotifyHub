<script setup lang="ts">
// features/hotlist/components/MoreMenu.vue —— 「更多」菜单（订阅货架的低频操作：查看全部 / 删除）
// 菜单渲染在触发按钮旁（不 Teleport），货架内的按钮都能按卡片定位；方向键切换、Esc 关闭并把焦点还给触发按钮。
import { nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import Icon from '@/components/Icon.vue'

export interface MoreMenuItem {
  key: string
  label: string
  icon?: string
  /** 危险操作：只在悬停时泛红，真正的红色留给确认弹窗 */
  danger?: boolean
  ariaLabel?: string
}

defineProps<{ items: MoreMenuItem[]; label?: string }>()
const emit = defineEmits<{ select: [key: string] }>()

const menuId = `hl-more-${useId()}`
const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)
const triggerRef = ref<HTMLButtonElement | null>(null)

function menuItems(): HTMLButtonElement[] {
  return Array.from(rootRef.value?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])
}
async function focusItem(index: number): Promise<void> {
  await nextTick()
  const items = menuItems()
  if (items.length) items[(index + items.length) % items.length]?.focus()
}
function show(focusIndex = 0): void {
  open.value = true
  void focusItem(focusIndex)
}
function close(focusTrigger = false): void {
  open.value = false
  if (focusTrigger) void nextTick(() => triggerRef.value?.focus())
}
function toggle(): void {
  if (open.value) close()
  else show()
}
function pick(key: string): void {
  close(true)
  emit('select', key)
}
function onTriggerKeydown(e: KeyboardEvent): void {
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault()
    show(e.key === 'ArrowDown' ? 0 : -1)
  }
}
function onMenuKeydown(e: KeyboardEvent): void {
  const items = menuItems()
  const at = items.indexOf(document.activeElement as HTMLButtonElement)
  if (e.key === 'Escape') {
    e.preventDefault()
    close(true)
  } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault()
    void focusItem(at + (e.key === 'ArrowDown' ? 1 : -1))
  } else if (e.key === 'Tab') {
    close()
  }
}
function onDocClick(e: MouseEvent): void {
  if (open.value && rootRef.value && !rootRef.value.contains(e.target as Node)) close()
}
onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))
</script>

<template>
  <div ref="rootRef" class="hl-more" :class="{ 'is-open': open }">
    <button
      ref="triggerRef"
      type="button"
      class="m-btn m-btn-ghost hl-icon-btn"
      :aria-label="label || '更多操作'"
      :title="label || '更多操作'"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-controls="open ? menuId : undefined"
      @click="toggle"
      @keydown="onTriggerKeydown"
    >
      <Icon name="more" :size="16" />
    </button>
    <div v-if="open" :id="menuId" class="hl-more-menu" role="menu" @keydown="onMenuKeydown">
      <button
        v-for="it in items"
        :key="it.key"
        type="button"
        role="menuitem"
        class="hl-more-item"
        :class="{ 'is-danger': it.danger }"
        :aria-label="it.ariaLabel"
        @click="pick(it.key)"
      >
        <Icon v-if="it.icon" :name="it.icon" :size="15" />
        <span>{{ it.label }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.hl-more {
  position: relative;
}
.hl-more.is-open {
  z-index: 30;
}
.m-btn.m-btn.hl-icon-btn {
  width: 34px;
  height: 34px;
  padding: 0;
}
.hl-more.is-open .hl-icon-btn {
  color: var(--m-text);
  background: var(--m-fill-2);
}
.hl-more-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  min-width: 168px;
  padding: 5px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  border-radius: var(--radius-md);
  background: var(--m-glass);
  border: 1px solid var(--m-line-2);
  box-shadow: var(--shadow-lg);
  animation: hl-more-in var(--motion-fast) var(--easing);
}
@keyframes hl-more-in {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
}
.hl-more-item.hl-more-item {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 34px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  font: inherit;
  font-size: var(--fs-base);
  color: var(--m-text-2);
  text-align: left;
  white-space: nowrap;
  cursor: pointer;
}
.hl-more-item.hl-more-item:hover,
.hl-more-item.hl-more-item:focus-visible {
  outline: 0;
  color: var(--m-text);
  background: var(--m-fill-2);
}
.hl-more-item.hl-more-item.is-danger:hover,
.hl-more-item.hl-more-item.is-danger:focus-visible {
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 10%, transparent);
}
@media (prefers-reduced-motion: reduce) {
  .hl-more-menu {
    animation: none;
  }
}
</style>
