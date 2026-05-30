<script setup lang="ts">
// features/rapid/components/RapidStatusTabs.vue —— 秒传状态筛选浮岛
// 复用 dedup 的 .tab-seg 视觉；但这里切换的是列表状态筛选（非路由）。

import type { StatusFilter } from '../types'

defineProps<{ active: StatusFilter; counts: Record<StatusFilter, number> }>()
const emit = defineEmits<{ (e: 'change', filter: StatusFilter): void }>()

const TABS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'running', label: '进行中' },
  { key: 'failed', label: '失败' },
  { key: 'success', label: '成功' },
]
</script>

<template>
  <div class="tab-seg-wrap">
    <div class="tab-seg" role="tablist" aria-label="秒传任务筛选">
      <button
        v-for="t in TABS"
        :key="t.key"
        type="button"
        class="tab-seg-btn"
        role="tab"
        :data-tab="t.key"
        :aria-selected="active === t.key ? 'true' : 'false'"
        @click="emit('change', t.key)"
      >
        {{ t.label }}
        <span v-if="counts[t.key] > 0" class="rapid-tab-count">{{ counts[t.key] }}</span>
      </button>
    </div>
  </div>
</template>
