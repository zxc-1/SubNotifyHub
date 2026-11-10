<script setup lang="ts">
// features/rapid/components/RapidDoneItem.vue —— 「最近完成」海报网格的一格；整格是按钮，点开详情
// 已跳过 / 已取消去色；已入库和已清理（复制入库后删了中转文件，同样算已入库）保持原色。
import { computed } from 'vue'
import type { RapidMediaInfo, RapidTaskView } from '../types'
import { relativeTime, statusMeta } from '../utils'
import { episodeTag, taskTitle } from '../rapidView'
import RapidPosterThumb from './RapidPosterThumb.vue'

const props = defineProps<{ task: RapidTaskView; media?: RapidMediaInfo | null }>()
const emit = defineEmits<{ open: [task: RapidTaskView] }>()

const head = computed(() => taskTitle(props.task, props.media))
// 格子太窄，集号不和片名挤一行，标在海报左上角（同热榜海报的名次角标）
const episode = computed(() => episodeTag(head.value.file))
const meta = computed(() => statusMeta(String(props.task.status)))
const muted = computed(() => props.task.status !== 'success' && props.task.status !== 'cleaned')
</script>

<template>
  <li class="rapid-task-card rd" :class="{ 'is-muted': muted }" :data-task-id="task.task_id">
    <button type="button" class="rd-hit" :title="head.file" @click="emit('open', task)">
      <RapidPosterThumb class="rd-poster" :media="media" :file-name="head.file">
        <span v-if="episode" class="rd-ep m-num">{{ episode }}</span>
      </RapidPosterThumb>
      <span class="rd-title"><span class="rd-title-text">{{ head.title }}</span><span v-if="head.year" class="rd-year m-num">{{ head.year }}</span></span>
      <span class="rd-meta"><span class="m-status" :class="{ 'tone-ok': !muted }">{{ meta.label }}</span><span class="rd-time">{{ relativeTime(task.updated_at) }}</span></span>
    </button>
  </li>
</template>

<style scoped>
.rd {
  min-width: 0;
}
.rd-hit {
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 0;
  font: inherit;
  text-align: left;
  color: inherit;
  background: none;
  border: 0;
  cursor: pointer;
}
.rd-hit:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
  border-radius: var(--radius-md);
}
.rd-poster {
  width: 100%;
  aspect-ratio: 2 / 3;
  box-shadow: var(--m-card-shadow);
  transition:
    transform var(--motion) var(--easing),
    opacity var(--motion) var(--easing),
    filter var(--motion) var(--easing);
}
.rd-hit:hover .rd-poster {
  transform: translateY(-2px);
}
.rd-hit:hover .rd-poster :deep(img) {
  transform: scale(1.045);
}
.rd-ep {
  position: absolute;
  left: 6px;
  top: 6px;
  z-index: 1;
  height: 19px;
  padding: 0 6px;
  border-radius: 6px;
  display: grid;
  place-items: center;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--m-text);
  background: var(--m-rank-bg);
  border: 1px solid var(--m-line-2);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.rd-title {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  margin-top: 9px;
  font-size: 13px;
  font-weight: 600;
  color: var(--m-text);
}
.rd-title-text {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.rd-year {
  flex-shrink: 0;
  font-size: 11.5px;
  font-weight: 500;
  color: var(--m-text-3);
}
.rd-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
  margin-top: 4px;
}
.rd-meta .m-status {
  flex-shrink: 0;
  font-size: 11.5px;
}
/* 窄屏一行三格时时间先让位，省略掉也不撑出格子 */
.rd-time {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 11px;
  color: var(--m-text-3);
  white-space: nowrap;
}
.rd.is-muted .rd-poster {
  opacity: 0.55;
  filter: grayscale(0.6);
}
.rd.is-muted .rd-title {
  color: var(--m-text-2);
}
.rd.is-muted .rd-hit:hover .rd-poster {
  opacity: 0.8;
}
</style>
