<script setup lang="ts">
// features/rapid/components/RapidTaskCard.vue —— 单个秒传任务卡片
// 视觉复用 dedup 的 .dedup-card / .chip / .btn 体系；进度条用 rapid 私有样式。

import { computed } from 'vue'
import type { RapidTaskView } from '../types'
import {
  canCancel,
  canRetry,
  formatBytes,
  isByteProgressTask,
  progressPercent,
  relativeTime,
  sourceLabel,
  statusMeta,
  targetLabel,
  transferModeLabel,
  userFacingError,
} from '../utils'

const props = defineProps<{ task: RapidTaskView; busy?: boolean }>()
const emit = defineEmits<{
  (e: 'open', task: RapidTaskView): void
  (e: 'retry', taskId: string): void
  (e: 'cancel', taskId: string): void
}>()

const meta = computed(() => statusMeta(String(props.task.status)))
const chipClass = computed(() => {
  const tone = meta.value.tone
  if (tone === 'success') return 'success'
  if (tone === 'failed') return 'error'
  if (tone === 'running') return 'info'
  if (tone === 'waiting') return 'warning'
  if (tone === 'skipped') return 'warning'
  return ''
})
const showProgress = computed(
  () => isByteProgressTask(String(props.task.status)) && props.task.total_bytes > 0,
)
const percent = computed(() => progressPercent(props.task.progress_bytes, props.task.total_bytes))
const fileName = computed(() => {
  const p = props.task.source_path || props.task.source_identity || ''
  const parts = p.split('/').filter(Boolean)
  return parts.length ? parts[parts.length - 1] : p || props.task.task_id
})
const showRetry = computed(() => canRetry(String(props.task.status)))
const showCancel = computed(() => canCancel(String(props.task.status)))
</script>

<template>
  <div
    class="dedup-card rapid-task-card"
    :class="{ 'is-batch-child': !!task.batch_id }"
    role="button"
    tabindex="0"
    @click="emit('open', task)"
    @keydown.enter="emit('open', task)"
  >
    <div class="rapid-task-head">
      <span class="chip" :class="chipClass">{{ meta.label }}</span>
      <span class="rapid-task-name">{{ fileName }}</span>
      <span v-if="task.batch_id" class="chip" title="批量子任务">批量</span>
      <span class="rapid-task-time">{{ relativeTime(task.updated_at) }}</span>
    </div>

    <div class="rapid-task-meta">
      <span>{{ sourceLabel(task.source_type) }}</span>
      <span class="pip">·</span>
      <span>{{ task.provider || '—' }}</span>
      <span class="pip">→</span>
      <span>{{ targetLabel(task.target_type) }}</span>
      <template v-if="task.transfer_mode && task.transfer_mode !== 'reject'">
        <span class="pip">·</span>
        <span>{{ transferModeLabel(task.transfer_mode) }}</span>
      </template>
    </div>

    <div v-if="showProgress" class="rapid-progress">
      <div class="rapid-progress-track">
        <div class="rapid-progress-fill" :style="{ width: percent + '%' }" />
      </div>
      <span class="rapid-progress-text">
        {{ formatBytes(task.progress_bytes) }} / {{ formatBytes(task.total_bytes) }} ({{
          percent
        }}%)
      </span>
    </div>

    <div
      v-if="task.status === 'failed' && (task.error_code || task.error_message)"
      class="rapid-task-error"
    >
      <span class="rapid-err-msg">{{ userFacingError(task.error_code, task.error_message) }}</span>
    </div>

    <div class="rapid-task-actions" @click.stop>
      <button
        v-if="showRetry"
        type="button"
        class="btn btn-secondary btn-xs"
        :disabled="busy"
        @click="emit('retry', task.task_id)"
      >
        重试
      </button>
      <button
        v-if="showCancel"
        type="button"
        class="btn btn-danger btn-xs"
        :disabled="busy"
        @click="emit('cancel', task.task_id)"
      >
        取消
      </button>
      <button type="button" class="btn btn-ghost btn-xs" @click="emit('open', task)">详情</button>
    </div>
  </div>
</template>
