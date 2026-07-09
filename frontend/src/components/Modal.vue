<script setup lang="ts">
// components/Modal.vue —— 通用居中弹窗外框（结合 Teleport）
// 表单 / 确认 / 详情弹窗的统一基座。提供：淡入淡出 + 缩放动画、遮罩、玻璃态，
// 可访问性（焦点陷阱 / Escape / 关闭恢复焦点 / 滚动锁，复用 useDialogA11y）。
// 内容由各功能页通过默认 + footer 插槽注入；私有内容样式留在各自组件 scoped 里
// （slot 内容保留父组件 data-v，互不干扰）。根加 .legacy-page 让 slot 内的原子
// （.btn/.chip/.form-* 等）和设计 token 命中。
import { ref } from 'vue'
import IconButton from './IconButton.vue'
import { useDialogA11y } from '@/composables/useDialogA11y'

let modalIdSeq = 0

const props = withDefaults(
  defineProps<{
    open: boolean
    title?: string
    /** 对话框根元素 id（供 e2e / aria 定位用，可选） */
    id?: string
    /** 功能命名空间：在根上追加 .legacy-page-{feature}，让 slot 内 feature 私有原子
     *  （.form-input/.radio-option/.form-select/.form-group/.form-hint 等只在该命名空间下
     *  定义的样式）命中。不传则只有基座 .legacy-page（仅 .btn/.chip/.form-label 等共享原子）。 */
    feature?: 'dedup' | 'hotlist' | 'config' | 'crawler' | 'dashboard'
    /** 常用宽度预设：sm=380 / md=560 / lg=820 */
    size?: 'sm' | 'md' | 'lg'
    /** 自定义最大宽度（CSS 长度），优先于 size 预设，透传到 --modal-w */
    maxWidth?: string
    /** 是否允许点击遮罩 / Escape 关闭，默认 true */
    dismissible?: boolean
    /** 打开时是否锁定 body 滚动，默认 true */
    lockScroll?: boolean
    /** 隐藏自带头部（标题 + 关闭按钮），由内容自行渲染头部时使用 */
    hideHeader?: boolean
    /** 去掉 body 内边距，让内容铺满（如海报详情这类边到边网格布局） */
    flush?: boolean
    /** 让盒子贴合内容高度（height:fit-content），max-height 仍封顶后 body 内滚动。
     *  用于内部含 aspect-ratio 等会撑高 min-content 的布局（如海报画廊），
     *  否则盒子会卡在 max-height(90dvh) 而内容不足时底部留大片空白。 */
    fitContent?: boolean
    /** 抬高层级，置于普通 modal 之上（确认 / 输入弹窗用，保证从另一个 modal 里唤起时压在其上） */
    elevated?: boolean
  }>(),
  { size: 'md', dismissible: true, lockScroll: true, hideHeader: false, flush: false, elevated: false, fitContent: false },
)
const emit = defineEmits<{ close: [] }>()

const dialogRef = ref<HTMLElement | null>(null)
const titleId = `modal-title-${++modalIdSeq}`

useDialogA11y({
  isOpen: () => props.open,
  container: dialogRef,
  onClose: () => emit('close'),
  dismissible: () => props.dismissible,
  lockScroll: props.lockScroll,
})

function onBackdrop(e: MouseEvent): void {
  if (!props.dismissible) return
  if (e.target === e.currentTarget) emit('close')
}
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="open" :id="id" class="modal-overlay" :class="{ 'modal-overlay-elevated': elevated }" @click="onBackdrop">
        <div
          ref="dialogRef"
          class="modal legacy-page"
          :class="[`modal-${size}`, feature ? `legacy-page-${feature}` : null, { 'modal-flush': flush, 'modal-fit': fitContent }]"
          :style="maxWidth ? { '--modal-w': maxWidth } : undefined"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="title && !hideHeader ? titleId : undefined"
          tabindex="-1"
        >
          <div v-if="!hideHeader && (title || dismissible)" class="modal-header">
            <h3 v-if="title" :id="titleId">{{ title }}</h3>
            <IconButton v-if="dismissible" icon="x" aria-label="关闭" @click="emit('close')" />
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
/* 确认 / 输入弹窗：从另一个 modal 内唤起时压在其上（DOM 顺序不可靠，用更高层级保证） */
.modal-overlay-elevated {
  z-index: var(--z-modal-elevated);
}
.modal {
  position: relative;
  width: 100%;
  max-width: var(--modal-w, 560px);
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
  --modal-w: 380px;
}
.modal-md {
  --modal-w: 560px;
}
.modal-lg {
  --modal-w: 820px;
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
/* flush：内容边到边（海报详情等自带网格/图片布局），由内容自管内边距 */
.modal-flush .modal-body {
  padding: 0;
}
/* fitContent：盒子贴合内容高度，避免内部 aspect-ratio 撑高 min-content 后盒子卡在
   max-height(90dvh) 而内容不足时底部留白。max-height 仍封顶，超高时 body 内滚动。 */
.modal-fit {
  height: fit-content;
}
.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-5);
  border-top: 1px solid var(--divider);
}

/* reduced-transparency 降级：--glass-bg-strong 已由 shell.css 加深为近不透明，关掉模糊即可。 */
@media (prefers-reduced-transparency: reduce) {
  .modal-overlay {
    backdrop-filter: none;
  }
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
