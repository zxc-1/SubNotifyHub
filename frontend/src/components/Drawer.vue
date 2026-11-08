<script setup lang="ts">
// components/Drawer.vue —— 通用右侧/左侧抽屉（dedup / rapid / hotlist 详情面板统一基座）
// 提供：滑入滑出动画、遮罩、玻璃态（含 reduced-transparency 降级）、可访问性（焦点陷阱 /
// Escape / 滚动锁，复用 useDialogA11y）。内容由各功能页通过默认 + footer 插槽注入，
// 私有内容样式留在各自组件 scoped 里（slot 内容保留父组件 data-v，互不干扰）。
import { ref } from 'vue'
import IconButton from './IconButton.vue'
import { useDialogA11y } from '@/composables/useDialogA11y'

let drawerIdSeq = 0

const props = withDefaults(
  defineProps<{
    open: boolean
    title?: string
    side?: 'right' | 'left'
    /** 桌面端宽度（CSS 长度），默认 520px */
    width?: string
    /** 移动端(≤768px)呈现：fullscreen=全宽铺满 / sheet=底部抽屉 / none=保持桌面右侧 */
    mobile?: 'fullscreen' | 'sheet' | 'none'
    /** 是否允许点击遮罩 / Escape 关闭，默认 true */
    dismissible?: boolean
    /** 打开时是否锁定 body 滚动，默认 true */
    lockScroll?: boolean
  }>(),
  { side: 'right', width: '520px', mobile: 'fullscreen', dismissible: true, lockScroll: true },
)
const emit = defineEmits<{ close: [] }>()

const drawerRef = ref<HTMLElement | null>(null)
const titleId = `drawer-title-${++drawerIdSeq}`

useDialogA11y({
  isOpen: () => props.open,
  container: drawerRef,
  onClose: () => emit('close'),
  dismissible: () => props.dismissible,
  lockScroll: props.lockScroll,
})

function onBackdrop(): void {
  if (props.dismissible) emit('close')
}
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer-fade">
      <div v-if="open" class="drawer-backdrop" @click="onBackdrop" />
    </Transition>
    <Transition name="drawer">
      <aside
        v-if="open"
        ref="drawerRef"
        class="drawer legacy-page"
        :class="[`drawer-${side}`, `drawer-mobile-${mobile}`]"
        :style="{ '--drawer-w': width }"
        role="dialog"
        aria-modal="true"
        :aria-labelledby="title || $slots.hero ? titleId : undefined"
        tabindex="-1"
      >
        <!-- hero：整块替换标题行（如海报虚化横幅）；插槽内用 titleId 标注自己的标题，关闭按钮浮在右上角 -->
        <header v-if="$slots.hero" class="drawer-header drawer-header-hero">
          <slot name="hero" :title-id="titleId" />
          <IconButton class="drawer-close-float" icon="x" aria-label="关闭" @click="emit('close')" />
        </header>
        <header v-else class="drawer-header">
          <h3 v-if="title" :id="titleId" class="drawer-title">{{ title }}</h3>
          <slot name="header" />
          <IconButton icon="x" aria-label="关闭" @click="emit('close')" />
        </header>
        <div class="drawer-body">
          <slot />
        </div>
        <footer v-if="$slots.footer" class="drawer-footer">
          <slot name="footer" />
        </footer>
      </aside>
    </Transition>
  </Teleport>
</template>

<style scoped>
.drawer {
  position: fixed;
  top: 0;
  bottom: 0;
  width: var(--drawer-w, 520px);
  max-width: 92vw;
  background: var(--glass-bg-strong);
  box-shadow: var(--shadow-lg);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  z-index: var(--z-drawer);
  display: flex;
  flex-direction: column;
}
.drawer-right {
  right: 0;
  border-left: 1px solid var(--border-strong);
}
.drawer-left {
  left: 0;
  border-right: 1px solid var(--border-strong);
}
.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
  z-index: calc(var(--z-drawer) - 1);
}

.drawer-header {
  padding: 18px 22px;
  border-bottom: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}
.drawer-header-hero {
  position: relative;
  display: block;
  padding: 0;
  overflow: hidden;
}
.drawer-close-float {
  position: absolute;
  top: 12px;
  right: 12px;
  z-index: 2;
}
.drawer-title {
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  min-width: 0;
}
.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 20px 22px;
  scrollbar-width: none;
  -ms-overflow-style: none;
}
.drawer-body::-webkit-scrollbar {
  display: none;
}
:global(html.modal-open) {
  scrollbar-width: none;
  -ms-overflow-style: none;
}
.drawer-footer {
  padding: 14px 22px;
  border-top: 1px solid var(--border);
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  flex-shrink: 0;
}

/* ============ 移动端（≤768px） ============ */
@media (max-width: 768px) {
  .drawer-mobile-fullscreen {
    width: 100vw;
    max-width: 100vw;
    border-left: 0;
    border-right: 0;
  }
  .drawer-mobile-sheet {
    top: auto;
    left: 0;
    right: 0;
    bottom: 0;
    width: auto;
    max-width: none;
    height: 80vh;
    border-left: 0;
    border-right: 0;
    border-top: 1px solid var(--border-strong);
    border-radius: 18px 18px 0 0;
  }
}

/* ============ reduced-transparency 降级 ============
 * --glass-bg-strong 已由全局 shell.css 在此偏好下加深为近不透明，这里只需关掉模糊。 */
@media (prefers-reduced-transparency: reduce) {
  .drawer {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
  }
}

/* ============ 过渡 ============ */
.drawer-fade-enter-active,
.drawer-fade-leave-active {
  transition: opacity 220ms var(--easing);
}
.drawer-fade-enter-from,
.drawer-fade-leave-to {
  opacity: 0;
}
.drawer-enter-active,
.drawer-leave-active {
  transition: transform 260ms var(--easing);
}
.drawer-right.drawer-enter-from,
.drawer-right.drawer-leave-to {
  transform: translateX(100%);
}
.drawer-left.drawer-enter-from,
.drawer-left.drawer-leave-to {
  transform: translateX(-100%);
}
@media (max-width: 768px) {
  .drawer-mobile-sheet.drawer-enter-from,
  .drawer-mobile-sheet.drawer-leave-to {
    transform: translateY(100%);
  }
}
</style>
