<script setup lang="ts">
// features/media/components/QualityBadges.vue —— 版本质量徽标：分辨率 / HDR / 编码 / 片源（单色，只有 DV / HDR 带极淡色相）
import { computed } from 'vue'
import type { QualityTags } from '../quality'

const props = defineProps<{ tags: Partial<QualityTags> }>()

const badges = computed(() => {
  const t = props.tags
  const out: Array<{ text: string; cls: string }> = []
  if (t.res) out.push({ text: t.res, cls: 'is-res' })
  if (t.hdr) out.push({ text: t.hdr, cls: t.hdr === 'DV' ? 'is-dv' : 'is-hdr' })
  if (t.codec) out.push({ text: t.codec, cls: '' })
  if (t.source) out.push({ text: t.source, cls: 'is-muted' })
  return out
})
</script>

<template>
  <span v-if="badges.length" class="m-qrow">
    <span v-for="b in badges" :key="b.text" class="m-q" :class="b.cls">{{ b.text }}</span>
  </span>
</template>

<style scoped>
.m-qrow {
  display: inline-flex;
  flex-wrap: nowrap;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
}
</style>
