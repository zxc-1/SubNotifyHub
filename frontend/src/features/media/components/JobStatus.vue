<script setup lang="ts">
// features/media/components/JobStatus.vue —— 原生媒体任务的状态标签（文案和色调见 jobPresentation.ts）
import { computed } from 'vue'
import { jobState, type JobStateView, type Tone } from '../jobPresentation'

const props = defineProps<{
  state: string
  progress?: string | null
  /** 秒传、去重这类非媒体任务：给自己的文案和色调，不按媒体任务的状态表翻译 */
  label?: string
  tone?: Tone
}>()
const view = computed<Pick<JobStateView, 'label' | 'tone' | 'unknown'>>(() =>
  props.label !== undefined
    ? { label: props.label, tone: props.tone ?? 'neutral' }
    : jobState(props.state),
)
</script>

<template>
  <span
    class="m-job-status"
    :class="`is-${view.tone}`"
    :title="view.unknown ? `未知状态：${state}` : undefined"
  >
    <i class="m-job-status-dot" aria-hidden="true" />
    <span>{{ view.label }}</span>
    <span v-if="progress" class="m-job-status-progress">{{ progress }}</span>
  </span>
</template>

<style scoped>
.m-job-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid var(--m-line-2);
  background: var(--m-fill-1);
  color: var(--m-text-2);
  font-size: 12px;
  white-space: nowrap;
}
.m-job-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.85;
}
.m-job-status-progress {
  color: var(--m-text-3);
  font-variant-numeric: tabular-nums;
}
.is-info {
  color: var(--state-info);
  border-color: color-mix(in srgb, var(--state-info) 32%, transparent);
}
.is-info .m-job-status-dot {
  box-shadow: 0 0 8px var(--state-info);
}
.is-success {
  color: var(--state-success);
  border-color: color-mix(in srgb, var(--state-success) 30%, transparent);
}
.is-warning {
  color: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 32%, transparent);
}
.is-danger {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 32%, transparent);
}
</style>
