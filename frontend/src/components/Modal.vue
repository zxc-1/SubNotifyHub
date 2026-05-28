<script setup lang="ts">
// components/Modal.vue —— 通用 modal 外框（结合 Teleport）
import { watchEffect, onBeforeUnmount } from 'vue'
import IconButton from './IconButton.vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    title?: string
    size?: 'sm' | 'md' | 'lg'
    dismissible?: boolean
  }>(),
  { size: 'md', dismissible: true },
)
const emit = defineEmits<{ close: [] }>()

watchEffect(() => {
  if (typeof document === 'undefined') return
  document.body.classList.toggle('modal-open', props.open)
})
onBeforeUnmount(() => document.body.classList.remove('modal-open'))

function onBackdrop(e: MouseEvent): void {
  if (!props.dismissible) return
  if (e.target === e.currentTarget) emit('close')
}
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="open" class="modal-overlay" @click="onBackdrop">
        <div class="modal" :class="`modal-${size}`" role="dialog" aria-modal="true">
          <div v-if="title || dismissible" class="modal-header">
            <h3 v-if="title">{{ title }}</h3>
            <IconButton
              v-if="dismissible"
              icon="x"
              aria-label="关闭"
              @click="emit('close')"
            />
          </div>
          <div class="modal-body">
            <slot />
          </div>
          <div v-if="$slots.footer" class="modal-footer">
            <slot name="footer" />
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  background: rgba(0, 0, 0, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-4);
  backdrop-filter: blur(6px);
}
.modal {
  width: 100%;
  background: var(--glass-bg-strong);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  display: flex;
  flex-direction: column;
  max-height: 90dvh;
  overflow: hidden;
}
.modal-sm {
  max-width: 380px;
}
.modal-md {
  max-width: 560px;
}
.modal-lg {
  max-width: 820px;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--divider);
}
.modal-header h3 {
  font-size: var(--fs-md);
  font-weight: 600;
}
.modal-body {
  padding: var(--space-5);
  overflow-y: auto;
  flex: 1;
}
.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-5);
  border-top: 1px solid var(--divider);
}

.modal-enter-active,
.modal-leave-active {
  transition: opacity var(--motion) var(--easing);
}
.modal-enter-active .modal,
.modal-leave-active .modal {
  transition:
    transform var(--motion) var(--easing-out),
    opacity var(--motion) var(--easing);
}
.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}
.modal-enter-from .modal,
.modal-leave-to .modal {
  transform: translateY(8px) scale(0.98);
  opacity: 0;
}
</style>
