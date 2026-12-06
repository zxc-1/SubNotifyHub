<script setup lang="ts">
// features/subscriptions/components/RunHistory.vue —— 订阅详情的运行记录（/subscriptions/{id}/runs，游标分页）
// 每一轮写状态、结果（outcome）、保存了什么（effects）、从哪触发、什么时候；点了打开任务中心的详情抽屉。
// reloadKey 变了（订阅类任务结束）就从头重读。
import { watch } from 'vue'
import { useCursorList } from '@/api/media/pagination'
import { describeMediaError } from '@/api/media/errors'
import JobStatus from '@/features/media/components/JobStatus.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import { isTerminal } from '@/features/media/jobPresentation'
import { ago, durationsText, errorText, originLabel } from '@/features/tasks/taskView'
import type { JobView } from '@/types/media'
import { useSubscriptionsApi } from '../api'
import { outcomeLabel } from '../subscriptionView'

const PAGE = 20

const props = defineProps<{ subscriptionId: string; now: number; reloadKey: number }>()
const emit = defineEmits<{ open: [jobId: string] }>()
const api = useSubscriptionsApi()

const list = useCursorList<JobView, { id: string }>(
  (params, cursor, signal) => api.runs(params.id, { cursor, limit: PAGE }, signal),
  { id: props.subscriptionId },
)

watch(
  () => [props.subscriptionId, props.reloadKey] as const,
  ([id]) => void list.reset({ id }),
  { immediate: true },
)

function effectsText(job: JobView): string[] {
  const e = job.effects
  return [
    e.verified_files > 0 ? `保存 ${e.verified_files} 个文件` : null,
    e.committed_artifacts > 0 ? `STRM ${e.committed_artifacts}` : null,
    e.unknown_operations > 0 ? `${e.unknown_operations} 项待核实` : null,
  ].filter((t): t is string => t !== null)
}

function outcomeOf(job: JobView): string | null {
  const outcome = job.result?.outcome
  return typeof outcome === 'string' ? outcomeLabel(outcome) : null
}

function when(job: JobView): string {
  const created = Date.parse(job.created_at)
  const parts = [Number.isFinite(created) ? ago(created, props.now) : null]
  if (isTerminal(job.state) && job.finished_at) {
    parts.push(durationsText(job.active_duration_ms, job.wall_duration_ms))
  }
  return parts.filter(Boolean).join(' · ')
}
</script>

<template>
  <div class="rh">
    <p v-if="list.error.value" class="rh-error" role="alert">
      运行记录没读到：{{ describeMediaError(list.error.value).message }}
      <button type="button" class="m-btn m-btn-sm m-btn-ghost" @click="list.retry()">重试</button>
    </p>
    <p
      v-else-if="list.loaded.value && list.items.value.length === 0"
      class="rh-empty"
      data-test="runs-empty"
    >
      还没跑过：点「立即运行」，或者等定时到点。
    </p>
    <ul v-if="list.items.value.length > 0" class="rh-list">
      <li
        v-for="job in list.items.value"
        :key="job.job_id"
        class="rh-row"
        :data-run="job.job_id"
        role="button"
        tabindex="0"
        @click="emit('open', job.job_id)"
        @keydown.enter.prevent="emit('open', job.job_id)"
      >
        <span class="rh-state">
          <JobStatus :state="job.state" />
          <span v-if="outcomeOf(job)" class="rh-outcome">{{ outcomeOf(job) }}</span>
        </span>
        <span class="rh-effects">
          <span v-for="text in effectsText(job)" :key="text">{{ text }}</span>
          <span v-if="errorText(job.error)" class="rh-fail">{{ errorText(job.error) }}</span>
        </span>
        <span class="rh-meta">
          <span>{{ originLabel(job.context.origin) }}</span>
          <span class="m-num">{{ when(job) }}</span>
        </span>
      </li>
    </ul>
    <LoadMore
      v-if="list.items.value.length > 0"
      :has-more="list.hasMore.value"
      :loading="list.loading.value"
      :loaded="list.items.value.length"
      @more="list.loadMore()"
    />
  </div>
</template>

<style scoped>
.rh {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rh-empty,
.rh-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.rh-error {
  color: var(--state-error);
}
.rh-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.rh-row {
  display: grid;
  grid-template-columns: minmax(150px, 0.9fr) minmax(0, 1.4fr) minmax(140px, 0.8fr);
  align-items: center;
  gap: 6px 16px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--m-line);
  font-size: var(--fs-sm);
  cursor: pointer;
}
.rh-row:hover {
  background: var(--m-fill-1);
}
.rh-row:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.rh-state,
.rh-effects,
.rh-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  min-width: 0;
}
.rh-outcome {
  color: var(--m-text);
}
.rh-effects {
  color: var(--m-text-2);
}
.rh-fail {
  color: var(--state-error);
}
.rh-meta {
  justify-content: flex-end;
  color: var(--m-text-3);
}
@media (max-width: 768px) {
  .rh-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .rh-meta {
    justify-content: flex-start;
  }
}
</style>
