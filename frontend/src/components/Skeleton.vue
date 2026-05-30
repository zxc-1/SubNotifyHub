<script setup lang="ts">
// components/Skeleton.vue —— 骨架屏
withDefaults(
  defineProps<{
    width?: string
    height?: string
    rounded?: string
  }>(),
  { width: '100%', height: '14px', rounded: 'var(--radius-sm)' },
)
</script>

<template>
  <span class="skeleton" :style="{ width, height, borderRadius: rounded }" />
</template>

<style scoped>
.skeleton {
  display: inline-block;
  background: linear-gradient(
    90deg,
    var(--surface-1) 0%,
    var(--surface-3) 50%,
    var(--surface-1) 100%
  );
  background-size: 200% 100%;
  animation: shimmer 1.4s ease-in-out infinite;
}
@keyframes shimmer {
  0% {
    background-position: 200% 0;
  }
  100% {
    background-position: -200% 0;
  }
}
</style>
