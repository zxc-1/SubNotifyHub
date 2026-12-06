<script setup lang="ts">
// features/subscriptions/components/BatchBar.vue —— 批量模式贴在底部的操作条
// 已选几个（一次最多 max 个）、全选已加载的、清空；暂停 / 恢复 / 归档；完成（退出批量）。
import Icon from '@/components/Icon.vue'
import type { BatchAction } from '../api'

defineProps<{ count: number; max: number; loaded: number; busy: boolean }>()
const emit = defineEmits<{ act: [action: BatchAction]; selectAll: []; clear: []; exit: [] }>()
</script>

<template>
  <div class="bb" role="toolbar" aria-label="批量操作">
    <span class="bb-count m-num" data-test="batch-count"
      >已选 {{ count }} 个<small v-if="count >= max">（一次最多 {{ max }} 个）</small></span
    >
    <button
      type="button"
      class="m-btn m-btn-sm m-btn-ghost"
      data-test="select-all"
      :disabled="busy || loaded === 0"
      @click="emit('selectAll')"
    >
      全选已加载的
    </button>
    <button
      type="button"
      class="m-btn m-btn-sm m-btn-ghost"
      data-test="clear"
      :disabled="busy || count === 0"
      @click="emit('clear')"
    >
      清空
    </button>
    <span class="bb-spacer" />
    <button
      type="button"
      class="m-btn m-btn-sm m-btn-glass"
      data-batch="pause"
      :disabled="busy || count === 0"
      @click="emit('act', 'pause')"
    >
      <Icon name="pause" :size="14" />暂停
    </button>
    <button
      type="button"
      class="m-btn m-btn-sm m-btn-glass"
      data-batch="resume"
      :disabled="busy || count === 0"
      @click="emit('act', 'resume')"
    >
      <Icon name="play" :size="14" />恢复
    </button>
    <button
      type="button"
      class="m-btn m-btn-sm m-btn-glass bb-archive"
      data-batch="archive"
      :disabled="busy || count === 0"
      @click="emit('act', 'archive')"
    >
      <Icon name="trash" :size="14" />归档
    </button>
    <button
      type="button"
      class="m-btn m-btn-sm m-btn-primary"
      data-test="batch-exit"
      :disabled="busy"
      @click="emit('exit')"
    >
      完成
    </button>
  </div>
</template>

<style scoped>
.bb {
  position: sticky;
  bottom: 16px;
  z-index: 20;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 18px;
  padding: 10px 12px;
  border-radius: var(--radius-lg);
  background: var(--m-glass-bar);
  border: 1px solid var(--m-line-2);
  box-shadow: 0 18px 40px -20px rgba(0, 0, 0, 0.8);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
}
.bb-count {
  padding: 0 6px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text);
}
.bb-count small {
  margin-left: 4px;
  font-weight: 400;
  color: var(--state-warning);
}
.bb-spacer {
  flex: 1;
}
.bb-archive {
  color: var(--state-error);
}
</style>
