<script setup lang="ts">
// components/ToastStack.vue —— useToast 的视图层（App.vue 内挂一个）
import { useToast, type ToastItem } from '@/composables/useToast'

const { items, dismiss, pause, resume } = useToast()

// 抽成具名方法：避免在 @click 内联写多语句——prettier 会把内联多语句
// 拆成多行并丢分号，导致 Vue 模板编译报错（见 ToastStack.test.ts）。
function onAction(t: ToastItem): void {
  t.action?.onClick()
  dismiss(t.id)
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-stack" aria-live="polite" aria-atomic="false">
      <TransitionGroup name="toast">
        <div
          v-for="t in items"
          :key="t.id"
          class="toast"
          :class="`toast-${t.type}`"
          role="status"
          @mouseenter="pause(t.id)"
          @mouseleave="resume(t.id)"
          @focusin="pause(t.id)"
          @focusout="resume(t.id)"
        >
          <span class="toast-message">{{ t.message }}</span>
          <button v-if="t.action" class="toast-action" type="button" @click="onAction(t)">
            {{ t.action.label }}
          </button>
          <button class="toast-close" type="button" aria-label="关闭" @click="dismiss(t.id)">
            ×
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-stack {
  position: fixed;
  bottom: var(--space-5);
  right: var(--space-5);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  pointer-events: none;
  max-width: min(90vw, 420px);
}
.toast {
  pointer-events: auto;
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background: var(--glass-bg-strong);
  color: var(--text);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
  font-size: var(--fs-sm);
}
.toast-info {
  border-left: 3px solid var(--state-info);
}
.toast-success {
  border-left: 3px solid var(--state-success);
}
.toast-warn {
  border-left: 3px solid var(--state-warning);
}
.toast-error {
  border-left: 3px solid var(--state-error);
}
.toast-message {
  flex: 1;
  min-width: 0;
}
.toast-action {
  font-size: var(--fs-sm);
  color: var(--accent-text);
  font-weight: 500;
}
.toast-close {
  font-size: 18px;
  color: var(--text-faint);
  width: 20px;
  height: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.toast-close:hover {
  color: var(--text);
}

.toast-enter-active,
.toast-leave-active {
  transition: all var(--motion) var(--easing);
}
.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateX(16px);
}
</style>
