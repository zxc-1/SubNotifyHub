<script setup lang="ts">
// components/Drawer.vue —— 通用抽屉（P5 admin_dedup 迁移时扩展）
import { watchEffect, onBeforeUnmount } from 'vue'
import IconButton from './IconButton.vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    title?: string
    side?: 'right' | 'left'
    width?: string
  }>(),
  { side: 'right', width: '420px' },
)
const emit = defineEmits<{ close: [] }>()

watchEffect(() => {
  if (typeof document === 'undefined') return
  document.body.classList.toggle('modal-open', props.open)
})
onBeforeUnmount(() => document.body.classList.remove('modal-open'))
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div v-if="open" class="drawer-overlay" @click.self="emit('close')">
        <aside
          class="drawer"
          :class="`drawer-${side}`"
          :style="{ width }"
          role="dialog"
          aria-modal="true"
        >
          <header class="drawer-header">
            <h3 v-if="title">{{ title }}</h3>
            <IconButton icon="x" aria-label="关闭" @click="emit('close')" />
          </header>
          <div class="drawer-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="drawer-footer">
            <slot name="footer" />
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.drawer-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--z-drawer);
  background: rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(4px);
}
.drawer {
  position: fixed;
  top: 0;
  bottom: 0;
  background: var(--glass-bg-strong);
  border-left: 1px solid var(--glass-border);
  display: flex;
  flex-direction: column;
  box-shadow: var(--shadow-lg);
  max-width: 96vw;
}
.drawer-right {
  right: 0;
}
.drawer-left {
  left: 0;
  border-left: 0;
  border-right: 1px solid var(--glass-border);
}
.drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--divider);
}
.drawer-header h3 {
  font-size: var(--fs-md);
  font-weight: 600;
}
.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-5);
}
.drawer-footer {
  padding: var(--space-3) var(--space-5);
  border-top: 1px solid var(--divider);
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
}

.drawer-enter-active,
.drawer-leave-active {
  transition: opacity var(--motion) var(--easing);
}
.drawer-enter-active .drawer,
.drawer-leave-active .drawer {
  transition: transform var(--motion) var(--easing-out);
}
.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}
.drawer-right.drawer-enter-from,
.drawer-right.drawer-leave-to,
.drawer-enter-from .drawer-right,
.drawer-leave-to .drawer-right {
  transform: translateX(100%);
}
</style>
