<script setup lang="ts">
// features/media/components/ResultStrip.vue —— 受理 / 保存 / STRM / 刷新 / 通知五格结果
// 五格各看各的数据（API 规格 §9）：通知失败不说「媒体未保存」，Emby sent 只是「已请求刷新」。
import { computed } from 'vue'
import type { JobView } from '@/types/media'
import { resultStages } from '../jobPresentation'

const props = defineProps<{ job: JobView }>()
const stages = computed(() => resultStages(props.job))
</script>

<template>
  <ol class="m-result-strip" aria-label="任务结果">
    <li
      v-for="stage in stages"
      :key="stage.key"
      class="m-result-cell"
      :class="`is-${stage.state}`"
      :data-stage="stage.key"
    >
      <span class="m-result-label">{{ stage.label }}</span>
      <span class="m-result-detail">{{ stage.detail }}</span>
    </li>
  </ol>
</template>

<style scoped>
.m-result-strip {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.m-result-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
  min-width: 0;
}
.m-result-label {
  font-size: 11px;
  color: var(--m-text-3);
}
.m-result-detail {
  font-size: 13px;
  color: var(--m-text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.is-done {
  border-color: color-mix(in srgb, var(--state-success) 30%, transparent);
}
.is-done .m-result-detail {
  color: var(--state-success);
}
.is-active .m-result-detail {
  color: var(--state-info);
}
.is-unknown,
.is-partial {
  border-color: color-mix(in srgb, var(--state-warning) 38%, transparent);
  background: color-mix(in srgb, var(--state-warning) 7%, transparent);
}
.is-unknown .m-result-detail,
.is-partial .m-result-detail {
  color: var(--state-warning);
}
.is-failed {
  border-color: color-mix(in srgb, var(--state-error) 36%, transparent);
}
.is-failed .m-result-detail {
  color: var(--state-error);
}
.is-skipped .m-result-detail,
.is-none .m-result-detail {
  color: var(--m-text-3);
}
@media (max-width: 640px) {
  .m-result-strip {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
