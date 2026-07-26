<script setup lang="ts">
// features/rapid/components/RapidToolbar.vue —— 秒传任务工具栏（筛选即统计）
// 一条毛玻璃横栏：左侧计数 tab 紧凑成簇（「进行中」tab 自带呼吸点承担 live 指示），
// 待确认徽标仅 >0 时出现；右侧相对时间 + 图标化配置入口。
// 不再有独立状态胶囊/大数字统计——那两者与 tab 计数是同一份信息，砍到只剩一处。

import Icon from '@/components/Icon.vue'
import type { StatusFilter } from '../types'
import { relativeTime } from '../utils'

defineProps<{
  counts: { all: number; running: number; waiting: number; failed: number; success: number }
  active: StatusFilter
  /** 最近一次任务状态变更的时间戳（ms）；0 表示暂无任务 */
  latestAt: number
}>()
const emit = defineEmits<{ (e: 'change', filter: StatusFilter): void }>()

const TABS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'running', label: '进行中' },
  { key: 'failed', label: '失败' },
  { key: 'success', label: '成功' },
]
</script>

<template>
  <div class="rapid-toolbar">
    <div class="tab-seg rapid-toolbar-tabs" role="tablist" aria-label="秒传任务筛选">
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
        <span
          v-if="t.key === 'running' && counts.running > 0"
          class="rapid-live-dot"
          aria-hidden="true"
        />
        {{ t.label }}
        <span v-if="counts[t.key] > 0" class="rapid-tab-count">{{ counts[t.key] }}</span>
      </button>
    </div>

    <!-- 待确认是唯一需要用户动手的状态：仅在有货时以警示徽标出现，点击落到进行中筛选 -->
    <button
      v-if="counts.waiting > 0"
      type="button"
      class="rapid-waiting-chip"
      title="有任务等待确认，点击查看进行中任务"
      @click="emit('change', 'running')"
    >
      <span class="rapid-waiting-dot" />
      待确认 {{ counts.waiting }}
    </button>

    <div class="rapid-toolbar-right">
      <span v-if="latestAt" class="rapid-toolbar-time" title="最近任务更新时间">
        {{ relativeTime(latestAt) }}
      </span>
      <router-link
        to="/admin/config"
        class="rapid-toolbar-config"
        title="秒传配置"
        aria-label="秒传配置"
      >
        <Icon name="settings" :size="15" />
      </router-link>
    </div>
  </div>
</template>
