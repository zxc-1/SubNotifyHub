<script setup lang="ts">
// features/media/components/LocationBadge.vue —— 存储位置徽标（115 / STRM / 本地），与片源（REMUX 等）分开
defineProps<{ kind: '115' | 'strm' | 'local'; label: string; hint?: string }>()
</script>

<template>
  <span class="m-loc" :class="`is-${kind}`" :title="hint">{{ label }}</span>
</template>
