<script setup lang="ts">
// components/ToastStack.vue —— useToast 的视图层（App.vue 内挂一个）
import { useToast, type ToastItem } from '@/composables/useToast'

const { items, dismiss } = useToast()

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
        <div v-for="t in items" :key="t.id" class="toast" :class="`toast-${t.type}`" role="status">
          <span class="toast-message">{{ t.message }}</span>
          <button v-if="t.action" class="toast-action" type="button" @click="onAction(t)">
            {{ t.action.label }}
          </button>
          <button class="toast-close" type="button" aria-label="关闭通知" @click="dismiss(t.id)">
            ×
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
/* 顶部居中、顶栏下面。原来在右下角：那里有抽屉底部的按钮和几个浮动面板（配置「保存」、导入、去重进度），
   × 能用鼠标点之后会盖住它们（e2e 实测抽屉「关闭」被盖，见 #191）。
   整块 toast 不接鼠标，只有 × 和操作按钮接：底下的页面照样能点。 */
.toast-stack {
  position: fixed;
  /* 顶栏下沿：桌面 84px，手机 70～86px（随页面和滚动）；再空出几像素 */
  top: calc(max(var(--topbar-inset), env(safe-area-inset-top)) + 78px);
  left: 0;
  right: 0;
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-4);
  pointer-events: none;
}
.toast {
  pointer-events: none;
  max-width: min(100%, 420px);
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background: var(--glass-bg-strong);
  /* 顶部常压在页签、卡片标题上：背景只有九成多不透明，不模糊的话底下的字会透出来 */
  backdrop-filter: blur(var(--glass-blur)) saturate(1.4);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(1.4);
  color: var(--text);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
  font-size: var(--fs-sm);
}
@media (prefers-reduced-transparency: reduce) {
  .toast {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
  }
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
  pointer-events: auto;
  font-size: var(--fs-sm);
  color: var(--accent-text);
  font-weight: 500;
}
.toast-close {
  pointer-events: auto;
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
  transform: translateY(-8px);
}
</style>
