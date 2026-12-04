<script setup lang="ts">
// features/tasks/components/JobCard.vue —— 「需要处理」「进行中」里的一张任务卡
// 点标题区打开详情；需要处理的卡只给一个推荐动作，进行中的卡在后端允许时给「取消」。
import { computed } from 'vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import { jobProgressText, jobTitle, kindLabel } from '@/features/media/jobPresentation'
import type { JobView } from '@/types/media'
import { cooldownLeft, cooldownText } from '@/api/media/cooldown'
import { formatDateTime } from '@/utils/format'
import { writeKey } from '../writeKeys'
import {
  ago,
  attentionAction,
  attentionReason,
  durationText,
  durationsText,
  type ActionView,
  type CardAction,
} from '../taskView'

const props = defineProps<{
  job: JobView
  mode: 'attention' | 'running'
  busy?: boolean
  now: number
}>()
const emit = defineEmits<{ open: [job: JobView]; act: [job: JobView, action: CardAction] }>()

const title = computed(() => jobTitle(props.job))
const progressText = computed(() => jobProgressText(props.job))
const percent = computed(() => {
  const p = props.job.progress
  if (!p || typeof p.processed !== 'number' || typeof p.total !== 'number' || p.total <= 0)
    return null
  return Math.max(0, Math.min(100, Math.round((p.processed / p.total) * 100)))
})
const action = computed<ActionView | null>(() => {
  if (props.mode === 'attention') return attentionAction(props.job)
  return props.job.actions.cancel ? { action: 'cancel', label: '取消' } : null
})
// 被限流（429）时按 Retry-After 倒计时；「查看」类动作不发请求，不用倒数
const cooldown = computed(() => {
  const a = action.value?.action
  return a && a !== 'inspect' ? cooldownLeft(writeKey.job(a, props.job.job_id)) : 0
})
const detail = computed(() => {
  if (props.mode === 'attention') return attentionReason(props.job)
  const phase = props.job.progress?.phase
  return typeof phase === 'string' && phase ? `阶段：${phase}` : null
})
const kind = computed(() => kindLabel(props.job.kind))
const runningFor = computed(() =>
  props.mode === 'running' ? `已运行 ${durationText(props.job.active_duration_ms)}` : null,
)
// 进行中的卡写执行时长，悬停看执行和总计；需要处理的卡写多久以前，悬停看绝对时间
const durations = computed(() =>
  props.mode === 'running'
    ? durationsText(props.job.active_duration_ms, props.job.wall_duration_ms)
    : undefined,
)
const when = computed(() => {
  if (props.mode === 'running') return null
  const iso = props.job.finished_at ?? props.job.updated_at
  const at = Date.parse(iso)
  return Number.isFinite(at) ? { iso, text: ago(at, props.now), title: formatDateTime(at) } : null
})
</script>

<template>
  <article class="tc-job m-card" :data-job="job.job_id">
    <button type="button" class="tc-job-main" @click="emit('open', job)">
      <span class="tc-job-head">
        <strong class="tc-job-title">{{ title }}</strong>
        <JobStatus :state="job.state" />
      </span>
      <span class="tc-job-meta" :title="durations">
        {{ kind }}
        <template v-if="runningFor">· {{ runningFor }}</template>
        <template v-else-if="when">
          · <time :datetime="when.iso" :title="when.title">{{ when.text }}</time>
        </template>
      </span>
      <span v-if="detail" class="tc-job-detail">{{ detail }}</span>
      <span v-if="mode === 'running' && percent !== null" class="tc-progress" aria-hidden="true">
        <i :style="{ width: `${percent}%` }" />
      </span>
      <span v-if="progressText" class="tc-job-progress m-num">{{ progressText }}</span>
    </button>
    <div v-if="action" class="tc-job-actions">
      <button
        type="button"
        class="m-btn m-btn-sm"
        :class="action.action === 'inspect' ? 'm-btn-glass' : 'm-btn-primary'"
        :data-action="action.action"
        :disabled="busy || cooldown > 0"
        @click="action.action === 'inspect' ? emit('open', job) : emit('act', job, action.action)"
      >
        {{ cooldownText(action.label, cooldown) }}
      </button>
    </div>
  </article>
</template>

<style scoped>
.tc-job {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.tc-job-main {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 14px 16px 12px;
  text-align: left;
  color: inherit;
  font: inherit;
  background: none;
  border: 0;
  border-radius: var(--radius-lg) var(--radius-lg) 0 0;
  cursor: pointer;
}
.tc-job-main:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.tc-job-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-width: 0;
}
.tc-job-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--fs-base);
  color: var(--m-text);
}
.tc-job-meta,
.tc-job-progress {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.tc-job-detail {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  overflow-wrap: anywhere;
}
.tc-progress {
  display: block;
  height: 4px;
  border-radius: 999px;
  background: var(--m-fill-1);
  overflow: hidden;
}
.tc-progress i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--accent-2), var(--accent));
  transition: width var(--motion) var(--easing);
}
.tc-job-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 0 16px 14px;
}
</style>
