<script setup lang="ts">
// features/tasks/components/QueueList.vue —— 排队（按执行顺序）和延后（折叠）的紧凑列表
// 位置按显示顺序标：列表已经按 view=queue 的顺序排好（优先级高的先、同优先级先建的先）。
// 不用后端的 queue_position：它只是读列表那一刻的值，改完优先级、有任务进出排队后会和别的任务重号。
// 改优先级只对后端允许的任务（actions.reprioritize，即排队中和等待重试）。
import { cooldownHint, cooldownLeft } from '@/api/media/cooldown'
import JobStatus from '@/features/media/components/JobStatus.vue'
import { jobTitle, kindLabel } from '@/features/media/jobPresentation'
import type { JobView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { priorityOptions, until } from '../taskView'
import { writeKey } from '../writeKeys'

defineProps<{
  queued: JobView[]
  delayed: JobView[]
  busy?: ReadonlySet<string>
  now: number
  /** 暂停领取：排着的任务不会开始，在列表上面写明 */
  paused?: boolean
}>()
const emit = defineEmits<{ open: [job: JobView]; priority: [job: JobView, priority: number] }>()

// 改优先级被限流（429）时按 Retry-After 倒计时，到点前选择框锁住
const priorityCooldown = (job: JobView) => cooldownLeft(writeKey.job('priority', job.job_id))

function onPriority(job: JobView, event: Event): void {
  const value = Number((event.target as HTMLSelectElement).value)
  if (Number.isInteger(value) && value !== job.priority) emit('priority', job, value)
}
</script>

<template>
  <div class="tc-queue">
    <p v-if="paused && queued.length > 0" class="tc-paused" role="status" data-test="queue-paused">
      已暂停领取：下面的任务要恢复领取后才会开始
    </p>
    <ol v-if="queued.length > 0" class="tc-queue-list m-card">
      <li v-for="(job, i) in queued" :key="job.job_id" class="tc-queue-row" data-queue-row>
        <span class="tc-pos m-num">{{ i + 1 }}</span>
        <button type="button" class="tc-queue-main" @click="emit('open', job)">
          <strong>{{ jobTitle(job) }}</strong>
          <small>{{ kindLabel(job.kind) }}</small>
        </button>
        <JobStatus :state="job.state" />
        <span
          v-if="job.actions.reprioritize && priorityCooldown(job) > 0"
          class="tc-cooldown m-num"
          data-test="priority-cooldown"
          >{{ cooldownHint(priorityCooldown(job)) }}</span
        >
        <select
          v-if="job.actions.reprioritize"
          class="m-select tc-priority"
          :value="job.priority"
          :disabled="busy?.has(job.job_id) || priorityCooldown(job) > 0"
          :aria-label="`调整「${jobTitle(job)}」的优先级`"
          @change="onPriority(job, $event)"
        >
          <option v-for="p in priorityOptions(job.priority)" :key="p.value" :value="p.value">
            {{ p.label }}
          </option>
        </select>
      </li>
    </ol>
    <p v-else class="tc-empty m-card">没有排队的任务</p>

    <details v-if="delayed.length > 0" class="tc-delayed">
      <summary>延后 {{ delayed.length }} 个（还没到可以执行的时间）</summary>
      <ul class="tc-queue-list m-card">
        <li v-for="job in delayed" :key="job.job_id" class="tc-queue-row">
          <span class="tc-pos tc-when" :title="formatDateTime(job.available_at)">{{
            until(Date.parse(job.available_at), now)
          }}</span>
          <button type="button" class="tc-queue-main" @click="emit('open', job)">
            <strong>{{ jobTitle(job) }}</strong>
            <small>{{ kindLabel(job.kind) }}</small>
          </button>
          <JobStatus :state="job.state" />
        </li>
      </ul>
    </details>
  </div>
</template>

<style scoped>
.tc-queue-list {
  list-style: none;
  margin: 0;
  padding: 4px 0;
}
.tc-queue-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 16px;
}
.tc-queue-row + .tc-queue-row {
  border-top: 1px solid var(--m-line);
}
.tc-pos {
  flex: 0 0 auto;
  min-width: 24px;
  color: var(--m-text-3);
  font-size: var(--fs-sm);
}
.tc-when {
  min-width: 72px;
}
.tc-queue-main {
  flex: 1 1 auto;
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
  padding: 0;
  text-align: left;
  color: inherit;
  font: inherit;
  background: none;
  border: 0;
  cursor: pointer;
}
.tc-queue-main strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--m-text);
  font-weight: 500;
}
.tc-queue-main small {
  flex-shrink: 0;
  color: var(--m-text-3);
}
.tc-queue-main:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.tc-cooldown {
  flex: 0 0 auto;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
.tc-priority {
  flex: 0 0 auto;
  width: auto;
}
.tc-paused {
  margin: 0 0 8px;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
.tc-empty {
  margin: 0;
  padding: 18px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  text-align: center;
}
.tc-delayed {
  margin-top: 12px;
}
.tc-delayed > summary {
  margin-bottom: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  cursor: pointer;
}
</style>
