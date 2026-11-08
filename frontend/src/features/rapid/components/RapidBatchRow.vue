<script setup lang="ts">
// features/rapid/components/RapidBatchRow.vue —— 「进行中」里同一批量聚合成的一行
// 一句话说清整批：已入库 / 上传中 / 失败 / 已跳过 / 等待；分段条子任务少时一集一格，多了按状态成段。
// 计数口径见 rapidView.batchSummary（批量视图优先，没取到时按已加载的进行中子任务汇总）。
// 「展开」只列已加载的进行中子任务；已结束的子任务按状态落在「需要处理」「最近完成」里。
import { computed, ref } from 'vue'
import type { RapidBatchView, RapidMediaInfo, RapidTaskView } from '../types'
import { taskFileName } from '../utils'
import { batchCountLabel, batchSummary, routeText, taskTitle, type SegmentTone } from '../rapidView'
import RapidPosterThumb from './RapidPosterThumb.vue'
import RapidRunRow from './RapidRunRow.vue'

const props = defineProps<{
  batchId: string
  /** 这一批已加载的进行中子任务（按列表顺序） */
  tasks: RapidTaskView[]
  view?: RapidBatchView | null
  /** task_id → 媒体信息 */
  media: Record<string, RapidMediaInfo>
  busyIds?: ReadonlySet<string>
}>()
const emit = defineEmits<{ open: [task: RapidTaskView]; cancel: [taskId: string] }>()

const expanded = ref(false)

// 子行按文件名自然序（第 2 集排在第 10 集前），不沿用页面「最新在前」的倒序
const byName = new Intl.Collator('zh-CN', { numeric: true })
const ordered = computed(() => [...props.tasks].sort((a, b) => byName.compare(taskFileName(a), taskFileName(b))))

// 片名、海报取第一个命中 TMDB 的子任务；都没命中就用第一个子任务的文件名
const headTask = computed(() => ordered.value.find((t) => props.media[t.task_id]?.matched) ?? ordered.value[0])
const headMedia = computed(() => (headTask.value ? props.media[headTask.value.task_id] ?? null : null))
const head = computed(() => taskTitle(headTask.value, headMedia.value))
const route = computed(() => routeText(headTask.value))
const summary = computed(() => batchSummary(props.tasks, props.view))
const countLabel = computed(() => batchCountLabel(props.tasks, summary.value.total, headMedia.value))

interface Cell {
  tone: SegmentTone
  fill: number | null
  grow: number | null
  indet: boolean
}
// 少于等于 30 个子任务一格一个；多了每种状态一段，段长按数量
const cells = computed<Cell[]>(() => {
  const s = summary.value
  if (!s.perItem) return s.segments.map((seg) => ({ tone: seg.tone, fill: seg.fill, grow: seg.count, indet: seg.tone === 'run' && seg.fill == null }))
  return s.segments.flatMap((seg) =>
    Array.from({ length: seg.count }, (_, i) => ({ tone: seg.tone, fill: i === 0 ? seg.fill : null, grow: null, indet: seg.tone === 'run' && seg.fill == null })),
  )
})
</script>

<template>
  <li class="rapid-batch-row" :data-batch-id="batchId">
    <div class="rr rb-main">
      <RapidPosterThumb class="rr-poster" :media="headMedia" :file-name="head.file" />
      <div class="rr-title">
        <button type="button" class="rr-name" :title="head.file" :aria-expanded="expanded ? 'true' : 'false'" @click="expanded = !expanded">
          <span class="rr-name-text">{{ head.title }}</span>
          <span v-if="head.year" class="rr-year m-num">{{ head.year }}</span>
          <span class="rapid-ep">{{ countLabel }}</span>
        </button>
        <p class="rr-route"><span class="rr-path">{{ route.from }}<span class="rr-arrow" aria-hidden="true">→</span>{{ route.to }}</span></p>
      </div>
      <div class="rr-prog">
        <span class="m-status tone-run rr-status rb-status"><span>批量转存</span><span v-for="p in summary.parts" :key="p.text" class="rb-part" :class="`tone-${p.tone}`">{{ p.text }}</span></span>
        <div class="rb-segs" aria-hidden="true">
          <i v-for="(c, i) in cells" :key="i" class="rb-seg" :class="{ 'is-indet': c.indet }" :data-tone="c.tone" :style="c.grow != null ? { flexGrow: c.grow } : undefined"><b v-if="c.fill != null" :style="{ width: `${c.fill}%` }" /></i>
        </div>
      </div>
      <div class="rr-actions">
        <button type="button" class="m-btn m-btn-ghost m-btn-sm rb-toggle" :aria-expanded="expanded ? 'true' : 'false'" @click="expanded = !expanded">{{ expanded ? '收起' : '展开' }}</button>
      </div>
    </div>
    <ul v-if="expanded" class="rb-children">
      <RapidRunRow
        v-for="t in ordered"
        :key="t.task_id"
        :task="t"
        :media="media[t.task_id] ?? null"
        :busy="busyIds?.has(t.task_id)"
        nested
        @open="emit('open', $event)"
        @cancel="emit('cancel', $event)"
      />
    </ul>
  </li>
</template>

<style scoped>
/* 列宽、标题、进度条共用 rapid.css 的 .rr-*（与单任务行对齐），这里只放批量行自己的：一句话状态和分段条 */
/* 一句话状态窄屏会换行：分隔点画在每段左边的负边距里，落到行首时在容器外被裁掉，不留孤零零的「·」 */
.rb-status {
  flex-wrap: wrap;
  column-gap: 16px;
  row-gap: 2px;
  white-space: normal;
}
.rb-status::before {
  margin-right: -10px;
}
.rb-part {
  position: relative;
  margin-left: -16px;
  padding-left: 16px;
  white-space: nowrap;
}
.rb-part::before {
  content: '·';
  position: absolute;
  left: 0;
  width: 16px;
  text-align: center;
  color: var(--m-text-3);
}
.rb-part.tone-err {
  color: var(--state-error);
  font-weight: 600;
}
.rb-segs {
  grid-column: 1 / -1;
  display: flex;
  gap: 3px;
  height: 4px;
  min-width: 0;
}
.rb-seg {
  position: relative;
  flex: 1 1 0;
  min-width: 2px;
  border-radius: 3px;
  overflow: hidden;
  background: var(--m-fill-2);
}
.rb-seg[data-tone='ok'] {
  background: color-mix(in srgb, var(--state-success) 70%, transparent);
}
.rb-seg[data-tone='err'] {
  background: color-mix(in srgb, var(--state-error) 75%, transparent);
}
.rb-seg[data-tone='skip'] {
  background: color-mix(in srgb, var(--m-text-3) 35%, transparent);
}
.rb-seg[data-tone='run'] {
  background: var(--m-fill-3);
}
.rb-seg b {
  position: absolute;
  inset: 0 auto 0 0;
  background: linear-gradient(90deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 60%, transparent);
}
/* 在跑但没有字节进度：同单任务行的不确定进度，一道浅光扫过 */
.rb-seg.is-indet::after {
  content: '';
  position: absolute;
  inset: 0;
  width: 40%;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--m-text) 32%, transparent), transparent);
  animation: rapid-indet 1.6s ease-in-out infinite;
}
.rb-children {
  list-style: none;
  margin: 0;
  padding: 0 0 4px;
}
.rb-children > li {
  border-top: 1px dashed var(--m-line);
}
@media (prefers-reduced-motion: reduce) {
  .rb-seg.is-indet::after {
    animation: none;
  }
}
</style>
