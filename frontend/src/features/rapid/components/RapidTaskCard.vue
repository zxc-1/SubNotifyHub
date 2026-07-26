<script setup lang="ts">
// features/rapid/components/RapidTaskCard.vue —— 单个秒传任务卡片
// 视觉复用 dedup 的 .dedup-card / .chip / .btn 体系；卡片内部布局与进度条用 rapid 私有样式。
//
// 卡片高度固定（rapid.css 的 --rapid-card-h，与 utils 的 RAPID_CARD_HEIGHT 同源）：
// 状态行是「预留槽」，进度条 / 错误 / 结果文案三者占同一块空间，任一形态都不改变卡高，
// 虚拟列表的 itemHeight 才能恒等于真实行高。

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
  taskSummary,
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
const tone = computed(() => meta.value.tone)
const chipClass = computed(() => {
  const t = tone.value
  if (t === 'success') return 'success'
  if (t === 'failed') return 'error'
  if (t === 'running') return 'info'
  if (t === 'waiting' || t === 'skipped') return 'warning'
  return ''
})
const isRunning = computed(() => tone.value === 'running')

const showProgress = computed(
  () => isByteProgressTask(String(props.task.status)) && props.task.total_bytes > 0,
)
const percent = computed(() => progressPercent(props.task.progress_bytes, props.task.total_bytes))
const showError = computed(
  () => props.task.status === 'failed' && !!(props.task.error_code || props.task.error_message),
)
// 既没有进度条也没有报错时，状态槽用「当前结果」兜底，卡片不留空白。
const restLine = computed(() => taskSummary(props.task).result)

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
    :class="[`is-${tone}`, { 'is-batch-child': !!task.batch_id }]"
    role="button"
    tabindex="0"
    @click="emit('open', task)"
    @keydown.enter="emit('open', task)"
  >
    <!-- 左侧状态色条：不占文字空间，只给一眼可扫的状态锚点 -->
    <span class="rapid-task-rail" aria-hidden="true" />

    <div class="rapid-task-body">
      <div class="rapid-task-head">
        <span class="chip rapid-task-status" :class="chipClass">
          <span v-if="isRunning" class="rapid-live-dot" />
          {{ meta.label }}
        </span>
        <span v-if="task.batch_id" class="chip rapid-task-batch" title="批量子任务">批量</span>
        <span class="rapid-task-time">{{ relativeTime(task.updated_at) }}</span>
      </div>

      <div class="rapid-task-name" :title="fileName">{{ fileName }}</div>

      <div class="rapid-task-meta">
        <span class="rapid-route">
          <span class="rapid-route-node">{{ sourceLabel(task.source_type) }}</span>
          <span v-if="task.provider" class="rapid-route-sub">{{ task.provider }}</span>
          <span class="rapid-route-arrow" aria-hidden="true">→</span>
          <span class="rapid-route-node">{{ targetLabel(task.target_type) }}</span>
        </span>
        <span
          v-if="task.transfer_mode && task.transfer_mode !== 'reject'"
          class="rapid-task-mode"
          >{{ transferModeLabel(task.transfer_mode) }}</span
        >
      </div>

      <!-- 状态槽：进度 / 错误 / 结果三选一，高度恒定 -->
      <div class="rapid-task-slot">
        <div v-if="showProgress" class="rapid-progress">
          <div class="rapid-progress-track">
            <div class="rapid-progress-fill" :style="{ width: percent + '%' }" />
          </div>
          <div class="rapid-progress-text">
            <span class="rapid-progress-bytes">
              {{ formatBytes(task.progress_bytes) }} / {{ formatBytes(task.total_bytes) }}
            </span>
            <span class="rapid-progress-pct">{{ percent }}%</span>
          </div>
        </div>
        <p v-else-if="showError" class="rapid-task-error">
          <span class="rapid-err-msg">{{
            userFacingError(task.error_code, task.error_message)
          }}</span>
        </p>
        <p v-else class="rapid-task-rest">{{ restLine }}</p>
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
  </div>
</template>
