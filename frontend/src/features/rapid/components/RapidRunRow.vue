<script setup lang="ts">
// features/rapid/components/RapidRunRow.vue —— 「进行中」的一行：小海报 · 片名 / 年份 / 集号 / 版本 · 来源 → 目标 · 状态 + 进度 · 取消 / 详情
// 只有 hashing / uploading / moving 这类有字节进度的状态画确定进度条；其余状态用不确定进度条，不编百分比。
import { computed } from 'vue'
import QualityBadges from '@/features/media/components/QualityBadges.vue'
import { parseQuality } from '@/features/media/quality'
import type { RapidMediaInfo, RapidTaskView } from '../types'
import { canCancel, formatBytes, isByteProgressTask, progressPercent, statusMeta } from '../utils'
import { episodeTag, routeText, taskTitle } from '../rapidView'
import RapidPosterThumb from './RapidPosterThumb.vue'

const props = defineProps<{ task: RapidTaskView; media?: RapidMediaInfo | null; busy?: boolean; nested?: boolean }>()
const emit = defineEmits<{ open: [task: RapidTaskView]; cancel: [taskId: string] }>()

// 批量展开里的子行：片名、海报、来源都在批量行上了，子行写文件名，靠集号区分
const head = computed(() => taskTitle(props.task, props.nested ? null : props.media))
const episode = computed(() => episodeTag(head.value.file))
const route = computed(() => routeText(props.task))
// 移动任务不暴露内部来源（与详情抽屉同口径），版本徽标也来自内部文件名，一并不显示
const isMove = computed(() => props.task.transfer_mode === 'openlist_move' || props.task.status === 'moving')
const quality = computed(() => (isMove.value ? {} : parseQuality(head.value.file)))
const meta = computed(() => statusMeta(String(props.task.status)))
const byteProgress = computed(() => isByteProgressTask(String(props.task.status)) && props.task.total_bytes > 0)
const percent = computed(() => progressPercent(props.task.progress_bytes, props.task.total_bytes))
const bytesText = computed(() => {
  const t = props.task
  if (byteProgress.value) return `${formatBytes(t.progress_bytes)} / ${formatBytes(t.total_bytes)}`
  return t.total_bytes > 0 ? formatBytes(t.total_bytes) : '大小待定'
})
const cancellable = computed(() => canCancel(String(props.task.status)))
</script>

<template>
  <li class="rapid-task-card rr" :class="{ 'is-nested': nested }" :data-task-id="task.task_id">
    <RapidPosterThumb v-if="!nested" class="rr-poster" :media="media" :file-name="head.file" />
    <div class="rr-title">
      <button type="button" class="rr-name" :title="head.file" @click="emit('open', task)">
        <span class="rr-name-text">{{ head.title }}</span>
        <span v-if="head.year" class="rr-year m-num">{{ head.year }}</span>
        <span v-if="episode" class="rapid-ep">{{ episode }}</span>
      </button>
      <p v-if="!nested" class="rr-route">
        <span class="rr-path">{{ route.from }}<span class="rr-arrow" aria-hidden="true">→</span>{{ route.to }}</span>
        <QualityBadges class="rr-quality" :tags="quality" />
      </p>
    </div>
    <div class="rr-prog">
      <span class="m-status rr-status" :class="{ 'tone-run': task.status !== 'pending' }">{{ meta.label }}<b v-if="byteProgress" class="m-num"> · {{ percent }}%</b></span>
      <div class="rr-bar" :class="{ 'is-indet': !byteProgress }" role="progressbar" :aria-label="`${head.title} ${meta.label}`" :aria-valuenow="byteProgress ? percent : undefined" aria-valuemin="0" aria-valuemax="100">
        <i :style="byteProgress ? { width: `${percent}%` } : undefined" />
      </div>
      <span class="rr-bytes m-num">{{ bytesText }}</span>
    </div>
    <div class="rr-actions">
      <button v-if="cancellable || task.status === 'cancel_requested'" type="button" class="m-btn m-btn-ghost m-btn-sm" :disabled="busy || !cancellable" @click="emit('cancel', task.task_id)">取消</button>
      <button type="button" class="m-btn m-btn-ghost m-btn-sm rr-detail" @click="emit('open', task)">详情</button>
    </div>
  </li>
</template>
