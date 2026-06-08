<script setup lang="ts">
// components/SkinIcon.vue —— 皮肤两态图标(纯展示,不依赖 store)
// 火花皮肤 = 星芒 sparkle;经典皮肤 = 网格(海报墙)。
// 登录页 SkinToggle 与首页 TopBar 切换入口共用此组件:统一图标语言,且图标随当前皮肤切换形态(反映状态)。
// 尺寸交由使用方的 button svg 规则控制。
import type { Skin } from '@/design/tokens'

defineProps<{ skin: Skin }>()
</script>

<template>
  <svg
    class="skin-icon"
    :data-skin-variant="skin"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <template v-if="skin === 'spark'">
      <!-- 火花皮肤:星芒 -->
      <path
        d="M12 3l1.8 5.2a2 2 0 0 0 1.2 1.2L20 11l-5 1.6a2 2 0 0 0-1.2 1.2L12 19l-1.8-5.2a2 2 0 0 0-1.2-1.2L4 11l5-1.6a2 2 0 0 0 1.2-1.2z"
      />
      <path d="M18.5 4v2.6M19.8 5.3h-2.6" />
    </template>
    <template v-else>
      <!-- 经典皮肤:海报墙网格 -->
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.4" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.4" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.4" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.4" />
    </template>
  </svg>
</template>

<style scoped>
.skin-icon {
  display: block;
}
</style>
