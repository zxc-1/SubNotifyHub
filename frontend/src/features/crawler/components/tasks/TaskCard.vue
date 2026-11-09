<script setup lang="ts">
// features/crawler/components/tasks/TaskCard.vue —— 任务卡片（取代原表格行）
// 状态不单列，靠卡片色晕 + 顶边受光 + 结果行表达；整卡是一个透明按钮（编辑 / 选择模式下勾选），
// 运行 / 编辑 / 启用开关浮在其上。语义对齐 run_view_service：未启用 = 已暂停，runStatus=never = 等待首次运行。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import type { LiveRun, Task } from '../../api'
import { fmtFreq, formatTime, parseJobProgress, taskState, type TaskState } from '../../utils'
import { sourceLabel } from '../../sourceMap'
import { sourceColor, STATE_COLORS } from '../../tasksPalette'

const props = defineProps<{
  task: Task
  live: LiveRun | null
  // 已点运行、后端还没轮到它（手动运行逐个排队）
  queued?: boolean
  selecting: boolean
  selected: boolean
}>()
const emit = defineEmits<{ edit: []; run: []; toggle: [enabled: boolean]; select: [] }>()

const uid = `tc-${Math.random().toString(36).slice(2, 9)}`
const SW = 160
const SH = 38

// live_run 是全局唯一的运行快照；匹配上本任务时以它为准（WS 推送的任务状态可能稍晚一步）
const liveMatch = computed(() => (props.live?.plan_id != null && String(props.live.plan_id) === String(props.task.id) ? props.live : null))
const state = computed<TaskState>(() => (liveMatch.value ? 'running' : taskState(props.task)))
const color = computed(() => STATE_COLORS[state.value])

const progress = computed(() => {
  const lr = liveMatch.value
  if (!lr) return null
  const raw = Number(lr.progress_pct)
  const jobs = parseJobProgress(lr.progress_text)
  return {
    pct: Number.isFinite(raw) ? Math.min(100, Math.max(0, Math.round(raw))) : 0,
    text: jobs ? `进度 ${jobs.done} / ${jobs.total}` : '',
  }
})

const resultText = computed(() => {
  if (props.queued && !liveMatch.value) return '已提交，等待开始'
  switch (state.value) {
    case 'running':
      return '运行中'
    case 'fail':
      return '上次运行失败'
    case 'off':
      return '已暂停'
    case 'pending':
      return '等待首次运行'
    default:
      return `抓到 ${Number(props.task.lastCount ?? 0)} 条`
  }
})

const metaText = computed(() => {
  const t = props.task
  const freq = fmtFreq(t.freq)
  const last = t.lastRun ? formatTime(t.lastRun) : ''
  if (state.value === 'running') return [progress.value?.text, freq].filter(Boolean).join(' · ')
  if (state.value === 'off') return last ? `上次 ${last} · ${freq}` : freq
  if (state.value === 'pending') return freq
  return [last, freq].filter(Boolean).join(' · ')
})

const sources = computed(() => {
  const seen = new Set<string>()
  const out: Array<{ label: string; color: string }> = []
  for (const raw of props.task.sources ?? []) {
    const label = sourceLabel(raw)
    if (!label || seen.has(label)) continue
    seen.add(label)
    out.push({ label, color: sourceColor(raw) })
  }
  return out
})
// 未选板块时规划器按默认板块抓取（crawler/scheduler/planner.py）
const sectionText = computed(() => (props.task.sections ?? []).filter(Boolean).join(' · ') || '默认板块')
const keywords = computed(() => (props.task.keywords ?? []).map((k) => String(k).trim()).filter(Boolean))

// 近 7 次运行入库量；全 0 / 无数据画一条虚线基线
const spark = computed(() => {
  const vals = (props.task.spark ?? []).map((v) => Math.max(0, Number(v) || 0))
  const max = Math.max(0, ...vals)
  if (!vals.length || max === 0) return null
  const series = vals.length === 1 ? [vals[0], vals[0]] : vals
  const pts = series.map((v, i) => [(i / (series.length - 1)) * SW, SH - 3 - (v / max) * (SH - 8)] as const)
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ')
  const [lx, ly] = pts[pts.length - 1]
  return { line, area: `${line} L${SW} ${SH} L0 ${SH} Z`, dot: { left: `${(lx / SW) * 100}%`, top: `${(ly / SH) * 100}%` } }
})

function activate(): void {
  if (props.selecting) emit('select')
  else emit('edit')
}

function onToggle(e: Event): void {
  const el = e.target as HTMLInputElement
  const next = el.checked
  // 以 store 为准：切换成功后 enabled 变化再翻转，失败则保持原状
  el.checked = props.task.enabled
  emit('toggle', next)
}
</script>

<template>
  <article
    class="tc tasks-row"
    :class="[`is-${state}`, { 'is-selected': selecting && selected }]"
    :style="{ '--c': color }"
    :data-id="task.id"
    data-test="task-card"
  >
    <button
      type="button"
      class="tc-hit"
      data-test="task-hit"
      :aria-label="selecting ? `选择「${task.name}」` : `${task.name}，${resultText}`"
      :aria-pressed="selecting ? (selected ? 'true' : 'false') : undefined"
      :title="selecting ? '点击选择' : '点击编辑'"
      @click="activate"
    ></button>
    <span v-if="selecting" class="tc-check" data-test="task-check" aria-hidden="true"><Icon name="check" :size="13" /></span>

    <div class="tc-top">
      <span v-for="s in sources" :key="s.label" class="tc-src"><i :style="{ background: s.color }"></i>{{ s.label }}</span>
      <div v-if="!selecting" class="tc-acts">
        <button
          type="button"
          class="tc-icon"
          data-act="run"
          :data-id="task.id"
          :disabled="queued"
          :title="queued ? '已提交，等待结果' : '立即运行'"
          :aria-label="queued ? `「${task.name}」已提交，等待结果` : `立即运行「${task.name}」`"
          @click="emit('run')"
        >
          <Icon name="play" :size="13" />
        </button>
        <button type="button" class="tc-icon" data-act="edit" :data-id="task.id" title="编辑" :aria-label="`编辑「${task.name}」`" @click="emit('edit')">
          <Icon name="edit" :size="14" />
        </button>
        <label class="tc-switch" :title="task.enabled ? '启用中' : '已暂停'">
          <input
            type="checkbox"
            role="switch"
            data-act="toggle"
            :data-id="task.id"
            :checked="task.enabled"
            :aria-label="`启用「${task.name}」`"
            @change="onToggle"
          />
          <span class="tc-switch-track" aria-hidden="true"></span>
        </label>
      </div>
    </div>

    <h3 class="tc-name">{{ task.name }}</h3>
    <div class="tc-sec">{{ sectionText }}</div>
    <div class="tc-kws">
      <template v-if="keywords.length">
        <span v-for="k in keywords" :key="k" class="tc-kw">#{{ k }}</span>
      </template>
      <span v-else class="tc-kw is-any" data-test="task-kw-any" title="没有设关键词：按来源与板块抓取全部帖子">不限关键词</span>
    </div>

    <div class="tc-bot">
      <div class="tc-spark" title="近 7 次运行入库量" aria-hidden="true" @click="activate">
        <svg v-if="spark" :viewBox="`0 0 ${SW} ${SH}`" preserveAspectRatio="none">
          <defs>
            <linearGradient :id="`${uid}-fill`" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" :stop-color="color" stop-opacity="0.35" />
              <stop offset="1" :stop-color="color" stop-opacity="0" />
            </linearGradient>
          </defs>
          <path :d="spark.area" :fill="`url(#${uid}-fill)`" />
          <path :d="spark.line" class="tc-spark-line" vector-effect="non-scaling-stroke" />
        </svg>
        <svg v-else :viewBox="`0 0 ${SW} ${SH}`" preserveAspectRatio="none">
          <line x1="0" :x2="SW" :y1="SH - 2" :y2="SH - 2" class="tc-spark-base" vector-effect="non-scaling-stroke" />
        </svg>
        <i v-if="spark" class="tc-spark-dot" :style="spark.dot"></i>
      </div>
      <div class="tc-res">
        <div class="tc-r1" data-test="task-result"><i aria-hidden="true"></i>{{ resultText }}</div>
        <div class="tc-r2">{{ metaText }}</div>
      </div>
    </div>

    <span
      v-if="state === 'running'"
      class="tc-prog"
      :class="{ 'is-indeterminate': !progress }"
      :style="progress ? { width: `${progress.pct}%` } : undefined"
      data-test="task-progress"
      aria-hidden="true"
    ></span>
  </article>
</template>

<style scoped>
/* 卡片：--c 为状态色（色晕 / 顶边受光 / 发丝边 / 走势线共用） */
.tc {
  --c: #34d399;
  position: relative;
  isolation: isolate;
  overflow: hidden;
  min-width: 0;
  padding: 18px 18px 16px;
  border-radius: 20px;
  border: 1px solid transparent;
  background:
    radial-gradient(300px 160px at 0% 0%, color-mix(in srgb, var(--c) 14%, transparent), transparent 70%) padding-box,
    linear-gradient(180deg, rgba(28, 29, 36, 0.9), rgba(16, 17, 22, 0.92)) padding-box,
    linear-gradient(180deg, color-mix(in srgb, var(--c) 34%, rgba(255, 255, 255, 0.1)), rgba(255, 255, 255, 0.04) 55%) border-box;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.05),
    0 24px 50px -36px rgba(0, 0, 0, 0.9);
  transition:
    transform var(--motion-base) var(--easing),
    box-shadow var(--motion-base) var(--easing);
}
.tc::before {
  content: '';
  position: absolute;
  top: 0;
  left: 14%;
  right: 14%;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--c), transparent);
  opacity: 0.7;
  pointer-events: none;
}
.tc:hover {
  transform: translateY(-3px);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.06),
    0 30px 60px -30px rgba(0, 0, 0, 0.9),
    0 0 0 1px color-mix(in srgb, var(--c) 25%, transparent);
}
:root[data-theme='light'] .tc {
  background:
    radial-gradient(300px 160px at 0% 0%, color-mix(in srgb, var(--c) 10%, transparent), transparent 70%) padding-box,
    linear-gradient(180deg, #fff, #fafbfd) padding-box,
    linear-gradient(180deg, color-mix(in srgb, var(--c) 40%, rgba(15, 23, 42, 0.1)), rgba(15, 23, 42, 0.05) 55%) border-box;
  box-shadow:
    inset 0 1px 0 #fff,
    0 18px 40px -30px rgba(15, 23, 42, 0.35);
}
/* 暂停：灰色晕减半，内容压暗（顶行开关保持可读） */
.tc.is-off {
  --c: rgba(148, 163, 184, 0.6);
}
.tc.is-off :is(.tc-name, .tc-sec, .tc-kws, .tc-bot) {
  opacity: 0.62;
}

/* 整卡点击层：在内容之上（透明），动作按钮与走势再浮在它上面 */
.tc-hit {
  position: absolute;
  inset: 0;
  z-index: 1;
  border-radius: inherit;
  background: transparent;
  cursor: pointer;
}
.tc-hit:focus-visible {
  outline: none;
  box-shadow: inset 0 0 0 2px var(--accent);
}

.tc-top {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 28px;
}
.tc-src {
  height: 22px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: 7px;
  font-size: var(--fs-xs);
  font-weight: 700;
  letter-spacing: 0.03em;
  color: var(--text);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.tc-src i {
  width: 6px;
  height: 6px;
  border-radius: 2px;
}
.tc-acts {
  position: relative;
  z-index: 2;
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 2px;
}
.tc-icon {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  color: var(--muted);
  opacity: 0;
  transition:
    opacity var(--motion-fast) var(--easing),
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.tc-icon:hover:not(:disabled) {
  color: var(--text);
  background: var(--surface-3);
}
.tc-icon:disabled {
  cursor: not-allowed;
}
.tc:hover .tc-icon:disabled,
.tc:focus-within .tc-icon:disabled {
  opacity: 0.4;
}
.tc:hover .tc-icon,
.tc:focus-within .tc-icon {
  opacity: 1;
}
@media (hover: none) {
  .tc-icon {
    opacity: 1;
  }
  .tc-icon:disabled {
    opacity: 0.4;
  }
}
.tc-switch {
  position: relative;
  width: 36px;
  height: 21px;
  margin-left: 6px;
  flex: none;
}
.tc-switch input {
  position: absolute;
  inset: 0;
  z-index: 1;
  width: 100%;
  height: 100%;
  opacity: 0;
  cursor: pointer;
}
.tc-switch-track {
  position: absolute;
  inset: 0;
  border-radius: var(--radius-pill);
  background: var(--surface-3);
  box-shadow: inset 0 0 0 1px var(--border);
  transition: background var(--motion-fast) var(--easing);
}
.tc-switch-track::after {
  content: '';
  position: absolute;
  top: 2.5px;
  left: 2.5px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
  transition: transform var(--motion-base) var(--easing);
}
.tc-switch input:checked + .tc-switch-track {
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 12px -2px color-mix(in srgb, var(--accent) 70%, transparent);
}
.tc-switch input:checked + .tc-switch-track::after {
  transform: translateX(15px);
}
.tc-switch input:focus-visible + .tc-switch-track {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.tc-name {
  margin-top: 16px;
  font-size: 18px;
  font-weight: 650;
  letter-spacing: -0.01em;
  line-height: 1.3;
  color: var(--text-strong);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tc-sec {
  margin-top: 4px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tc-kws {
  display: flex;
  gap: 6px;
  margin-top: 10px;
  min-height: 22px;
  overflow: hidden;
}
.tc-kw {
  flex: none;
  height: 22px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: #fcd34d;
  background: rgba(251, 191, 36, 0.1);
}
:root[data-theme='light'] .tc-kw {
  color: #b45309;
}
/* 没设关键词：同一枚标签的虚线空心版，读作「这一栏没有筛选」，不再写一句每张卡都一样的说明 */
.tc-kw.is-any {
  padding: 0 7px;
  font-weight: 500;
  color: var(--text-faint);
  background: none;
  border: 1px dashed color-mix(in srgb, var(--text-faint) 50%, transparent);
}
:root[data-theme='light'] .tc-kw.is-any {
  color: var(--text-faint);
}

.tc-bot {
  display: flex;
  align-items: flex-end;
  gap: 16px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--divider);
}
/* 走势浮在点击层上（保留悬停提示），点它同样触发卡片动作 */
.tc-spark {
  position: relative;
  z-index: 2;
  flex: 1;
  min-width: 0;
  height: 38px;
  cursor: pointer;
}
.tc-spark svg {
  width: 100%;
  height: 100%;
  display: block;
  overflow: visible;
}
.tc-spark-line {
  fill: none;
  stroke: var(--c);
  stroke-width: 2;
  stroke-linejoin: round;
  filter: drop-shadow(0 0 4px var(--c));
}
.tc-spark-base {
  stroke: var(--border-strong);
  stroke-dasharray: 3 4;
}
.tc-spark-dot {
  position: absolute;
  width: 6px;
  height: 6px;
  margin: -3px 0 0 -3px;
  border-radius: 50%;
  background: var(--c);
  box-shadow: 0 0 6px var(--c);
}
.tc-res {
  flex: none;
  max-width: 60%;
  text-align: right;
  white-space: nowrap;
}
.tc-r1 {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
}
.tc-r1 i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--c);
  box-shadow: 0 0 8px var(--c);
}
.tc.is-running .tc-r1 i {
  animation: tc-pulse 1.4s ease-in-out infinite;
}
.tc.is-fail .tc-r1 {
  color: #fb7185;
}
:root[data-theme='light'] .tc.is-fail .tc-r1 {
  color: #e11d48;
}
.tc-r2 {
  margin-top: 3px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 底边进度：匹配 live_run 时按真实百分比，否则走不确定动画 */
.tc-prog {
  position: absolute;
  left: 0;
  bottom: 0;
  z-index: 2;
  height: 2px;
  overflow: hidden;
  background: linear-gradient(90deg, #60a5fa, #a78bfa);
  box-shadow: 0 0 12px #60a5fa;
  transition: width var(--motion-slow) var(--easing);
  pointer-events: none;
}
.tc-prog::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.8), transparent);
  transform: translateX(-100%);
  animation: tc-shimmer 2s ease-in-out infinite;
}
.tc-prog.is-indeterminate {
  width: 36%;
  animation: tc-indeterminate 1.6s var(--easing) infinite;
}

/* 选择模式：左上勾选圈，选中描 accent 边 */
.tc-check {
  position: absolute;
  top: 14px;
  left: 14px;
  z-index: 3;
  width: 22px;
  height: 22px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  color: transparent;
  background: rgba(10, 10, 12, 0.5);
  box-shadow: inset 0 0 0 1.5px rgba(255, 255, 255, 0.45);
  pointer-events: none;
}
:root[data-theme='light'] .tc-check {
  background: #fff;
  box-shadow: inset 0 0 0 1.5px rgba(15, 23, 42, 0.3);
}
.tc-check + .tc-top {
  padding-left: 32px;
}
.tc.is-selected {
  box-shadow:
    0 0 0 2px var(--accent),
    0 24px 50px -30px rgba(0, 0, 0, 0.9);
}
.tc.is-selected .tc-check {
  color: #0a0a0a;
  background: var(--accent);
  box-shadow: none;
}

@keyframes tc-pulse {
  50% {
    opacity: 0.35;
  }
}
@keyframes tc-shimmer {
  60%,
  100% {
    transform: translateX(100%);
  }
}
@keyframes tc-indeterminate {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(280%);
  }
}
</style>
