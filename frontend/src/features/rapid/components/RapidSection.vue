<script setup lang="ts">
// features/rapid/components/RapidSection.vue —— 秒传页的一个区：标题 + 全量计数、内容、空态、「加载更多」
// 计数是这个区涵盖的状态的全量（后端 status_counts），不是已加载的条数；已加载的条数写在「加载更多」旁边。
import { computed } from 'vue'
import type { SectionKey } from '../utils'

const props = defineProps<{
  sectionKey: SectionKey
  title: string
  total: number
  shown: number
  hasMore: boolean
  loadingMore: boolean
  emptyText: string
}>()
defineEmits<{ more: [] }>()

// 实时推送改了状态、计数还没刷新时，全量可能比已显示的少；显示时取大的那个
const totalShown = computed(() => Math.max(props.total, props.shown))
</script>

<template>
  <section class="rs" :data-section="sectionKey">
    <h2 class="m-section-title">{{ title }}<span class="m-count m-num">{{ totalShown }}</span></h2>
    <slot v-if="shown" />
    <p v-else class="rs-empty m-card">{{ emptyText }}</p>
    <div v-if="hasMore" class="rs-more">
      <span class="rs-more-info m-num">已显示 {{ shown }} / {{ totalShown }}</span>
      <button type="button" class="m-btn m-btn-glass m-btn-sm" data-test="load-more" :disabled="loadingMore" @click="$emit('more')">{{ loadingMore ? '加载中…' : '加载更多' }}</button>
    </div>
  </section>
</template>

<style scoped>
.rs-empty {
  padding: 22px 18px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  text-align: center;
}
.rs-more {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-top: 16px;
}
.rs-more-info {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
</style>
