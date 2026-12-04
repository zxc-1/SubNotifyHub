<script setup lang="ts">
// features/tasks/components/ExternalTaskCard.vue —— 「进行中」里秒传、去重扫描的摘要卡
// 任务中心只显示摘要和取消；详情链到秒传页、重复清理页，不在这里重做（设计 6.1）。
import { computed } from 'vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import type { TaskCenterDedupTask, TaskCenterRapidTask } from '@/types/media'
import { dedupCard, rapidCard } from '../taskView'

type ExternalTask = TaskCenterRapidTask | TaskCenterDedupTask

const props = defineProps<{ task: ExternalTask; busy?: boolean }>()
const emit = defineEmits<{ cancel: [task: ExternalTask]; retry: [task: ExternalTask] }>()

// task.engine 是后端给的判别字段
const view = computed(() =>
  props.task.engine === 'rapid' ? rapidCard(props.task) : dedupCard(props.task),
)
const link = computed(() =>
  props.task.engine === 'rapid'
    ? { to: '/admin/rapid', label: '去秒传页' }
    : { to: '/admin/dedup', label: '去重复清理' },
)
</script>

<template>
  <article class="tc-ext m-card" :data-engine="task.engine" :data-task="task.task_id">
    <div class="tc-ext-head">
      <strong class="tc-ext-title">{{ view.title }}</strong>
      <JobStatus :state="task.native_state" :label="view.stateLabel" :tone="view.tone" />
    </div>
    <span v-if="view.percent !== null" class="tc-progress" aria-hidden="true">
      <i :style="{ width: `${view.percent}%` }" />
    </span>
    <p v-if="view.progressText" class="tc-ext-progress m-num">{{ view.progressText }}</p>
    <div class="tc-ext-actions">
      <RouterLink :to="link.to" class="m-btn m-btn-sm m-btn-ghost">{{ link.label }}</RouterLink>
      <button
        v-if="task.actions.cancel"
        type="button"
        class="m-btn m-btn-sm m-btn-glass"
        data-action="cancel"
        :disabled="busy"
        @click="emit('cancel', task)"
      >
        取消
      </button>
      <button
        v-else-if="task.actions.retry"
        type="button"
        class="m-btn m-btn-sm m-btn-primary"
        data-action="retry"
        :disabled="busy"
        @click="emit('retry', task)"
      >
        重试
      </button>
    </div>
  </article>
</template>

<style scoped>
.tc-ext {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px 16px;
  min-width: 0;
}
.tc-ext-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.tc-ext-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--m-text);
}
.tc-ext-progress {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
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
.tc-ext-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
