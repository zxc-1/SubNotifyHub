<script setup lang="ts">
// features/config/components/BrandMark.vue —— 服务品牌标识（只用于展示）
// SVG 与首页服务状态卡（features/dashboard/components/ServiceCard.vue）同源，改动时两边一起改。

export type BrandName = 'telegram' | 'cloud115' | 'mediahelp'

defineProps<{ name: BrandName }>()
</script>

<template>
  <span class="brand-mark" :data-brand="name">
    <!-- Telegram -->
    <svg aria-hidden="true" v-if="name === 'telegram'" viewBox="0 0 24 24" fill="#26A5E4">
      <path
        d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z"
      />
    </svg>
    <!-- 115 -->
    <svg aria-hidden="true" v-else-if="name === 'cloud115'" viewBox="0 0 24 24" fill="#2196F3">
      <path
        d="M19.35 10.04C18.67 6.59 15.64 4 12 4 9.11 4 6.6 5.64 5.35 8.04 2.34 8.36 0 10.91 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z"
      />
      <text x="12" y="15" text-anchor="middle" font-size="7" font-weight="bold" fill="#fff">
        115
      </text>
    </svg>
    <!-- MediaHelp -->
    <svg aria-hidden="true" v-else-if="name === 'mediahelp'" viewBox="0 0 24 24" fill="#E53935">
      <circle cx="12" cy="12" r="11" fill="#E53935" />
      <path d="M7 16V8h1.5l3.5 5 3.5-5H17v8h-1.5v-5.5l-3 4.5h-1l-3-4.5V16H7z" fill="#fff" />
    </svg>
  </span>
</template>

<style scoped>
.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
}
.brand-mark svg {
  width: 62%;
  height: 62%;
}
</style>
