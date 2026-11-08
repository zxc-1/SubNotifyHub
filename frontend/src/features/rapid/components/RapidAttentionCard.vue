<script setup lang="ts">
// features/rapid/components/RapidAttentionCard.vue —— 「需要处理」的一张卡：失败 / 等待确认
// 失败：人话错误（认不出的英文原因不原样展示）+ 能在配置页修好的给修复入口，主按钮重试；独立失败任务可删除本地记录。
// 等待确认：说明继续后怎么传，主按钮继续入库，次按钮取消任务。
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import QualityBadges from '@/features/media/components/QualityBadges.vue'
import { parseQuality } from '@/features/media/quality'
import type { RapidMediaInfo, RapidTaskView } from '../types'
import { canDeleteTask, canRetry, formatBytes, relativeTime, statusMeta, taskSummary, userFacingError } from '../utils'
import { episodeTag, fixHint, routeText, taskTitle } from '../rapidView'
import RapidPosterThumb from './RapidPosterThumb.vue'

const props = defineProps<{ task: RapidTaskView; media?: RapidMediaInfo | null; busy?: boolean }>()
const emit = defineEmits<{
  open: [task: RapidTaskView]
  retry: [taskId: string]
  confirm: [taskId: string]
  cancel: [taskId: string]
  delete: [taskId: string]
}>()

const waiting = computed(() => props.task.status === 'awaiting_confirmation')
const head = computed(() => taskTitle(props.task, props.media))
const episode = computed(() => episodeTag(head.value.file))
const route = computed(() => routeText(props.task))
const isMove = computed(() => props.task.transfer_mode === 'openlist_move')
const quality = computed(() => (isMove.value ? {} : parseQuality(head.value.file)))
const meta = computed(() => statusMeta(String(props.task.status)))
const note = computed(() => {
  if (waiting.value) {
    const s = taskSummary(props.task)
    return `${s.result}。${s.detail}`
  }
  return userFacingError(props.task.error_code, props.task.error_message)
})
const fix = computed(() => (waiting.value ? null : fixHint(props.task.error_code)))
const retryable = computed(() => !waiting.value && canRetry(String(props.task.status)))
const deletable = computed(() => canDeleteTask(props.task))
</script>

<template>
  <article class="rapid-task-card ac m-card" :class="waiting ? 'is-warn' : 'is-err'" :data-task-id="task.task_id">
    <RapidPosterThumb class="ac-poster" :media="media" :file-name="head.file" />
    <div class="ac-main">
      <div class="ac-head">
        <h3 class="ac-title" :title="head.file">
          <span class="ac-title-text">{{ head.title }}</span>
          <span v-if="head.year" class="ac-year m-num">{{ head.year }}</span>
          <span v-if="episode" class="rapid-ep ac-ep">{{ episode }}</span>
          <QualityBadges class="ac-quality" :tags="quality" />
        </h3>
        <span class="m-status" :class="waiting ? 'tone-warn' : 'tone-err'">{{ meta.label }}</span>
      </div>
      <p v-if="head.matched" class="ac-file" :title="head.file">{{ head.file }}</p>
      <p class="ac-meta">
        <span>{{ route.from }}<span class="ac-arrow" aria-hidden="true">→</span>{{ route.to }}</span>
        <span v-if="task.total_bytes > 0" class="m-num">{{ formatBytes(task.total_bytes) }}</span>
        <span>{{ relativeTime(task.updated_at) }}</span>
      </p>
      <p class="ac-note">
        <Icon name="alert" :size="14" />
        <span>{{ note }}<RouterLink v-if="fix" :to="fix.to" class="ac-fix">{{ fix.text }}</RouterLink></span>
      </p>
      <div class="ac-actions">
        <template v-if="waiting">
          <button type="button" class="m-btn m-btn-primary m-btn-sm" :disabled="busy" @click="emit('confirm', task.task_id)">继续入库</button>
          <button type="button" class="m-btn m-btn-glass m-btn-sm" :disabled="busy" @click="emit('cancel', task.task_id)">取消任务</button>
        </template>
        <template v-else>
          <button v-if="retryable" type="button" class="m-btn m-btn-primary m-btn-sm" :disabled="busy" @click="emit('retry', task.task_id)"><Icon name="refresh" :size="14" />重试</button>
          <button v-if="deletable" type="button" class="m-btn m-btn-ghost m-btn-sm" :disabled="busy" aria-label="删除失败任务" title="只删除本地失败记录，不会删除网盘文件" @click="emit('delete', task.task_id)">删除</button>
        </template>
        <button type="button" class="m-btn m-btn-ghost m-btn-sm ac-detail" @click="emit('open', task)">详情</button>
      </div>
    </div>
  </article>
</template>

<style scoped>
.ac {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 16px;
  padding: 16px;
}
.ac-poster {
  width: 64px;
  aspect-ratio: 2 / 3;
  align-self: start;
}
.ac-main {
  min-width: 0;
}
.ac-head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.ac-title {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--m-text);
}
.ac-title-text {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ac-year {
  flex-shrink: 0;
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--m-text-3);
}
.ac-ep,
.ac-quality {
  align-self: center;
}
.ac-file {
  margin-top: 2px;
  font-size: 12px;
  color: var(--m-text-3);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
/* 每段整体换行；分隔点画在后一段左边的负边距里，换到行首时被裁掉，不留孤零零的「·」 */
.ac-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  column-gap: 16px;
  margin-top: 3px;
  overflow: hidden;
  font-size: 12px;
  color: var(--m-text-3);
}
.ac-meta > span {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ac-meta > span + span {
  position: relative;
  margin-left: -16px;
  padding-left: 16px;
}
.ac-meta > span + span::before {
  content: '·';
  position: absolute;
  left: 0;
  width: 16px;
  text-align: center;
  opacity: 0.6;
}
.ac-arrow {
  margin: 0 5px;
  opacity: 0.7;
}
.ac-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 10px;
  padding: 9px 11px;
  border-radius: 9px;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--m-text-2);
  background: var(--m-fill-1);
}
.ac-note > svg {
  flex-shrink: 0;
  margin-top: 2px;
}
.ac.is-err .ac-note > svg {
  color: var(--state-error);
}
.ac.is-warn .ac-note > svg {
  color: var(--state-warning);
}
.ac-fix {
  margin-left: 8px;
  font-weight: 600;
  color: var(--accent-text, var(--accent));
  text-decoration: none;
  white-space: nowrap;
}
.ac-fix::after {
  content: ' →';
}
.ac-fix:hover {
  text-decoration: underline;
}
.ac-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 12px;
}
/* 详情始终靠右：窄屏换到第二行时也在右边，不落到行首 */
.ac-detail {
  margin-left: auto;
}
@media (max-width: 768px) {
  .ac {
    grid-template-columns: 48px minmax(0, 1fr);
    gap: 12px;
    padding: 14px;
  }
  .ac-poster {
    width: 48px;
  }
  .ac-quality {
    display: none;
  }
}
/* 手机：状态挪到片名上面一行，片名独占整行宽度；修复入口单独一行，不和错误原因挤在一起 */
@media (max-width: 480px) {
  .ac-head {
    flex-direction: column-reverse;
    align-items: stretch;
    gap: 4px;
  }
  .ac-head > .m-status {
    align-self: flex-start;
  }
  .ac-fix {
    display: block;
    margin: 4px 0 0;
    white-space: normal;
  }
}
</style>
