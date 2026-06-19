<script setup lang="ts">
// components/SkinToggle.vue —— 皮肤开关(浮动入口)
// 主要用于登录/改密页:这些页是 blank 布局、没有 TopBar,需要一个可见的皮肤切换入口。
// 经典 ↔ 火花。状态走 useTheme 门面,与 TopBar 按钮 / ⌘K 命令同源。

import { useTheme } from '@/composables/useTheme'
import SkinIcon from '@/components/SkinIcon.vue'

// variant: fab=浮动胶囊(独立浮层);bar=嵌入外壳顶栏 flex 流(非浮层,避免压住 bar 内元素)
withDefaults(defineProps<{ variant?: 'fab' | 'bar' }>(), { variant: 'fab' })

const { skin, toggleSkin } = useTheme()
</script>

<template>
  <button
    class="skin-fab"
    :class="{ 'is-spark': skin === 'spark', 'skin-fab--bar': variant === 'bar' }"
    type="button"
    :aria-pressed="skin === 'spark'"
    :title="skin === 'spark' ? '切换到经典皮肤' : '切换到火花皮肤'"
    :aria-label="skin === 'spark' ? '切换到经典皮肤' : '切换到火花皮肤'"
    @click="toggleSkin"
  >
    <SkinIcon :skin="skin" />
    <span class="skin-fab__label">{{ skin === 'spark' ? '火花' : '经典' }}</span>
  </button>
</template>

<style scoped>
.skin-fab {
  position: fixed;
  top: 22px;
  right: 24px;
  z-index: 1000;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 8px 14px;
  font-size: var(--fs-sm);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--w-fg, #eef3f7);
  background: rgba(0, 0, 0, 0.32);
  border: 1px solid rgba(255, 255, 255, 0.22);
  border-radius: 30px;
  cursor: pointer;
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  transition:
    color 0.2s,
    border-color 0.2s,
    background 0.2s,
    transform 0.15s;
}
.skin-fab:hover {
  transform: translateY(-1px);
  border-color: rgba(255, 190, 130, 0.6);
}
.skin-fab:focus-visible {
  outline: 2px solid #d97757;
  outline-offset: 2px;
}
.skin-fab svg {
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
}
/* bar 变体:嵌入外壳顶栏 flex 流,去除浮层定位 → 不再压住 bar 内的 LIVE 等元素 */
.skin-fab--bar {
  position: static;
  top: auto;
  right: auto;
  z-index: auto;
}
/* 火花皮肤(浅色)下的浮动开关:深字浅底,保证可读 */
.skin-fab.is-spark {
  color: #2b2722;
  background: rgba(255, 255, 255, 0.7);
  border-color: rgba(120, 100, 84, 0.22);
}
.skin-fab.is-spark:hover {
  border-color: rgba(217, 119, 87, 0.6);
}
@media (max-width: 479px) {
  .skin-fab__label {
    display: none;
  }
  .skin-fab {
    padding: 9px;
  }
}
</style>
