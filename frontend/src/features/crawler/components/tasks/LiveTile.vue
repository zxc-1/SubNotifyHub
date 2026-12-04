<script setup lang="ts">
// features/crawler/components/tasks/LiveTile.vue —— 便当格主块：正在抓取
// 运行中：旋转锥形渐变描边 + 刻度仪表盘（只用 live_run.progress_pct）+ 声呐波纹；
// 左栏上半是计划名与来源 / 板块，下半是本次入库、已运行、失败作业三个数字和整宽作业条
// （进度是「已完成作业 / 总作业」，run_view_service；作业太多时作业条按类别画比例块）。
// 旧后端没有 saved / started_ms / jobs_* 时对应数字不显示，作业条按进度文字推算。
// 空闲：LIVE 熄灭，整块换成「上次抓取」与「立即运行」；一个任务都没有时给新建入口。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import BentoTile from './BentoTile.vue'
import type { LiveRun, Task } from '../../api'
import { formatElapsed, formatTime, parseJobProgress, taskState } from '../../utils'
import { sourceLabel } from '../../sourceMap'
import { sourceColor } from '../../tasksPalette'
import { jobStrip, ringDash } from '../../tasksViz'

const props = defineProps<{
  live: LiveRun | null
  lastTask: Task | null
  // 后端排队等着跑的手动运行个数（不含正在跑的这个）
  queued?: number
  // 计算已运行时长用的当前时间（毫秒）；父组件每分钟更新，缺省取渲染时的时间
  now?: number
}>()
const emit = defineEmits<{ run: [id: string]; create: [] }>()

// SVG 渐变 id 需全页唯一
const uid = `lt-${Math.random().toString(36).slice(2, 9)}`

const S = 272
const R = 106
const W = 15
const C = S / 2

const pct = computed(() => {
  const p = Number(props.live?.progress_pct)
  return Number.isFinite(p) ? Math.min(100, Math.max(0, Math.round(p))) : 0
})
const arc = computed(() => ringDash(pct.value, R))
const ticks = computed(() =>
  Array.from({ length: 60 }, (_, i) => {
    const a = (i / 60) * Math.PI * 2 - Math.PI / 2
    const major = i % 5 === 0
    const r1 = R + 18
    const r2 = R + (major ? 27 : 23)
    return {
      x1: C + r1 * Math.cos(a),
      y1: C + r1 * Math.sin(a),
      x2: C + r2 * Math.cos(a),
      y2: C + r2 * Math.sin(a),
      major,
      on: props.live != null && i / 60 < pct.value / 100,
    }
  }),
)
const progress = computed(() => parseJobProgress(props.live?.progress_text))
const progressText = computed(() => {
  const p = progress.value
  if (p) return `进度 ${p.done} / ${p.total}`
  return String(props.live?.progress_text ?? '').trim()
})
const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined)
const strip = computed(() => {
  const p = progress.value
  if (!p) return null
  return jobStrip({ ...p, running: num(props.live?.jobs_running), failed: num(props.live?.jobs_failed) })
})
const stripRest = computed(() => {
  const c = strip.value?.counts
  if (!c) return ''
  return [c.cur ? `进行中 ${c.cur}` : '', c.wait ? `等待 ${c.wait}` : ''].filter(Boolean).join(' · ')
})
const stripLabel = computed(() => {
  const c = strip.value?.counts
  if (!c) return ''
  return `作业进度：完成 ${c.ok}，失败 ${c.fail}，进行中 ${c.cur}，等待 ${c.wait}`
})
const saved = computed(() => num(props.live?.saved))
const failed = computed(() => num(props.live?.jobs_failed) ?? 0)
// 「1 小时 15 分」拆成数字和单位两种字号
const elapsedParts = computed(() => {
  const start = num(props.live?.started_ms)
  if (start == null || start <= 0) return []
  const text = formatElapsed((props.now ?? Date.now()) - start)
  // 保留原文空格：flex 项首尾空白不占位，视觉间距由 gap 决定，读屏 / 复制出来仍是「1 小时 15 分」
  return (text.match(/\d+|[^\d]+/g) ?? []).map((t) => ({ t, digit: /^\d+$/.test(t) }))
})

const liveSource = computed(() => String(props.live?.source ?? '').trim())
const liveSection = computed(() => String(props.live?.section ?? '').trim())

// 空闲态：上次抓取的任务与结果
const lastResult = computed(() => {
  const t = props.lastTask
  if (!t) return ''
  const when = t.lastRun ? formatTime(t.lastRun) : ''
  const state = taskState(t)
  const what = state === 'fail' ? '运行失败' : `抓到 ${Number(t.lastCount ?? 0)} 条`
  return when ? `${when} · ${what}` : what
})
</script>

<template>
  <BentoTile variant="live" name="正在抓取" hide-head class="lt-root" :class="{ 'is-running': live }" data-test="tile-live" aria-live="polite">
    <span v-if="live" class="lt-ring" aria-hidden="true"></span>
    <div class="lt-head">
      <span v-if="live" class="lt-pill"><i aria-hidden="true"></i>LIVE</span>
      <span v-else class="lt-pill is-idle"><i aria-hidden="true"></i>空闲</span>

      <template v-if="live">
        <div class="lt-kicker">正在抓取</div>
        <div class="lt-name bt-num" data-test="live-name">{{ live.plan_name || '抓取任务' }}</div>
        <div class="lt-chips">
          <span v-if="liveSource" class="lt-chip"><i :style="{ background: sourceColor(liveSource) }"></i>{{ sourceLabel(liveSource) }}</span>
          <span v-if="liveSection" class="lt-chip">{{ liveSection }}</span>
        </div>
      </template>
      <template v-else-if="lastTask">
        <div class="lt-kicker">上次抓取</div>
        <div class="lt-name bt-num" data-test="live-name">{{ lastTask.name }}</div>
        <div class="lt-sub">{{ lastResult }}</div>
      </template>
      <template v-else>
        <div class="lt-kicker">抓取任务</div>
        <div class="lt-name bt-num" data-test="live-name">还没有抓取任务</div>
        <div class="lt-sub">新建一条任务后，运行进度会显示在这里</div>
      </template>
    </div>

    <div class="lt-foot">
      <template v-if="live">
        <dl v-if="saved != null || elapsedParts.length || failed > 0" class="lt-stats">
          <div v-if="saved != null" data-test="live-saved">
            <dt>本次入库</dt>
            <dd><b class="bt-num">{{ saved.toLocaleString() }}</b>条</dd>
          </div>
          <div v-if="elapsedParts.length" data-test="live-elapsed">
            <dt>已运行</dt>
            <dd>
              <template v-for="(p, i) in elapsedParts" :key="i">
                <b v-if="p.digit" class="bt-num">{{ p.t }}</b>
                <span v-else :class="{ 'lt-stat-word': elapsedParts.length === 1 }">{{ p.t }}</span>
              </template>
            </dd>
          </div>
          <div v-if="failed > 0" class="is-fail" data-test="live-failed">
            <dt>失败作业</dt>
            <dd><b class="bt-num">{{ failed }}</b>个</dd>
          </div>
        </dl>
        <div v-if="strip" class="lt-strip" :class="`is-${strip.mode}`" data-test="live-strip" role="img" :aria-label="stripLabel">
          <i v-for="(sg, i) in strip.segs" :key="i" :class="sg.state" :style="strip.mode === 'blocks' ? { flexGrow: sg.n } : undefined"></i>
        </div>
        <div v-if="progressText" class="lt-legend" data-test="live-strip-legend">
          <b>{{ progressText }}</b>
          <span v-if="stripRest">{{ stripRest }}</span>
        </div>
        <div v-if="queued" class="lt-queued" data-test="live-queued">后面还有 {{ queued }} 个排队</div>
      </template>
      <button v-else-if="lastTask" type="button" class="lt-btn" data-test="live-run-last" @click="emit('run', lastTask.id)">
        <Icon name="play" :size="13" />
        立即运行
      </button>
      <button v-else type="button" class="lt-btn" data-test="live-create" @click="emit('create')">
        <Icon name="plus" :size="14" />
        新建任务
      </button>
    </div>

    <div class="lt-gauge" :class="{ 'is-idle': !live }" data-test="live-gauge">
      <template v-if="live">
        <span class="lt-ripple" aria-hidden="true"></span>
        <span class="lt-ripple" aria-hidden="true"></span>
        <span class="lt-ripple" aria-hidden="true"></span>
      </template>
      <svg :viewBox="`0 0 ${S} ${S}`" aria-hidden="true">
        <defs>
          <linearGradient :id="`${uid}-arc`" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stop-color="#34d399" />
            <stop offset="0.6" stop-color="#2dd4bf" />
            <stop offset="1" stop-color="#fbbf24" />
          </linearGradient>
          <radialGradient :id="`${uid}-core`">
            <stop offset="0" stop-color="#34d399" stop-opacity="0.16" />
            <stop offset="1" stop-color="#34d399" stop-opacity="0" />
          </radialGradient>
        </defs>
        <circle v-if="live" :cx="C" :cy="C" :r="R - 10" :fill="`url(#${uid}-core)`" />
        <line
          v-for="(t, i) in ticks"
          :key="i"
          :x1="t.x1"
          :y1="t.y1"
          :x2="t.x2"
          :y2="t.y2"
          :class="['lt-tick', { major: t.major, on: t.on }]"
        />
        <circle :cx="C" :cy="C" :r="R" class="lt-track" :stroke-width="W" />
        <circle
          v-if="live && pct > 0"
          :cx="C"
          :cy="C"
          :r="R"
          class="lt-arc"
          :stroke="`url(#${uid}-arc)`"
          :stroke-width="W"
          :stroke-dasharray="`${arc.length.toFixed(1)} ${arc.circumference.toFixed(1)}`"
          :transform="`rotate(-90 ${C} ${C})`"
        />
      </svg>
      <div class="lt-gauge-c">
        <template v-if="live">
          <span class="lt-pct bt-num">{{ pct }}<small>%</small></span>
          <span class="lt-gauge-label">进度</span>
        </template>
        <span v-else class="lt-gauge-label">空闲</span>
      </div>
    </div>
  </BentoTile>
</template>

<style scoped>
/* 左栏上下两区（计划在上、本次运行的数字和作业条在下），仪表盘跨三行垂直居中 */
.lt-root {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 272px;
  grid-template-rows: auto minmax(0, 1fr) auto;
  grid-template-areas:
    'head gauge'
    '. gauge'
    'foot gauge';
  column-gap: 28px;
  padding: 28px 30px;
}
/* 旋转锥形渐变描边：只在运行中出现，mask 只留 1px 边环 */
@property --lt-spin {
  syntax: '<angle>';
  initial-value: 0deg;
  inherits: false;
}
.lt-ring {
  position: absolute;
  inset: 0;
  padding: 1px;
  border-radius: inherit;
  pointer-events: none;
  background: conic-gradient(
    from var(--lt-spin),
    transparent 0 64%,
    color-mix(in srgb, var(--accent-2) 80%, transparent) 80%,
    #34d399 90%,
    transparent 100%
  );
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  animation: ltSpin 6s linear infinite;
}
@keyframes ltSpin {
  to {
    --lt-spin: 360deg;
  }
}
.lt-head {
  grid-area: head;
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.lt-foot {
  grid-area: foot;
  position: relative;
  min-width: 0;
  padding-top: 18px;
}
.lt-pill {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 26px;
  padding: 0 12px 0 10px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #6ee7b7;
  background: rgba(16, 185, 129, 0.12);
  box-shadow:
    inset 0 0 0 1px rgba(16, 185, 129, 0.35),
    0 0 24px -6px rgba(52, 211, 153, 0.6);
}
.lt-pill i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #34d399;
  box-shadow: 0 0 10px #34d399;
  animation: ltPulse 1.6s ease-in-out infinite;
}
.lt-pill.is-idle {
  letter-spacing: 0.04em;
  color: var(--muted);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.lt-pill.is-idle i {
  background: var(--text-faint);
  box-shadow: none;
  animation: none;
}
:root[data-theme='light'] .lt-pill:not(.is-idle) {
  color: #047857;
}
@keyframes ltPulse {
  50% {
    opacity: 0.35;
  }
}
.lt-kicker {
  margin-top: 22px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.lt-name {
  margin-top: 8px;
  font-size: 34px;
  line-height: 1.15;
  overflow-wrap: anywhere;
}
.lt-sub {
  margin-top: 10px;
  font-size: var(--fs-base);
  color: var(--muted);
}
.lt-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}
.lt-chip {
  height: 26px;
  padding: 0 10px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: 8px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.lt-chip i {
  width: 7px;
  height: 7px;
  border-radius: 2px;
}
.lt-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 30px;
  margin: 0 0 18px;
}
.lt-stats dt {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-faint);
}
.lt-stats dd {
  margin: 6px 0 0;
  display: flex;
  align-items: baseline;
  gap: 4px;
  font-size: var(--fs-sm);
  color: var(--muted);
  white-space: nowrap;
}
.lt-stats dd b {
  font-size: 26px;
}
.lt-stats dd .lt-stat-word {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
}
.lt-stats .is-fail b {
  background: linear-gradient(180deg, #fecdd3 10%, #fb7185);
  -webkit-background-clip: text;
  background-clip: text;
}
:root[data-theme='light'] .legacy-page-crawler .lt-stats .is-fail b {
  background: linear-gradient(180deg, #e11d48 20%, #be123c);
  -webkit-background-clip: text;
  background-clip: text;
}
/* 作业条：一个作业一段（太多时按类别画比例块），完成绿、失败红、进行中流光、等待暗槽 */
.lt-strip {
  display: flex;
  gap: 3px;
  height: 8px;
}
.lt-strip i {
  flex: 1 1 0;
  min-width: 2px;
  border-radius: 4px;
  background: var(--surface-3);
}
.lt-strip.is-blocks i {
  flex-basis: 0;
}
.lt-strip i.ok {
  background: linear-gradient(90deg, #34d399, #10b981);
  box-shadow: 0 0 10px -3px #34d399;
}
.lt-strip i.fail {
  background: linear-gradient(90deg, #fb7185, #f43f5e);
  box-shadow: 0 0 10px -3px #fb7185;
}
.lt-strip i.cur {
  background: linear-gradient(90deg, rgba(52, 211, 153, 0.25), #6ee7b7, rgba(52, 211, 153, 0.25));
  background-size: 200% 100%;
  animation: ltFlow 1.4s linear infinite;
}
@keyframes ltFlow {
  to {
    background-position: -200% 0;
  }
}
.lt-legend {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-top: 10px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.lt-legend b {
  color: var(--text);
  font-weight: 600;
}
.lt-queued {
  margin-top: 8px;
  font-size: var(--fs-sm, 12px);
  color: var(--muted);
}
.lt-btn {
  height: 36px;
  padding: 0 16px 0 14px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
  transition: background var(--motion-fast) var(--easing);
}
.lt-btn:hover {
  background: var(--surface-3);
}
.lt-gauge {
  grid-area: gauge;
  align-self: center;
  position: relative;
  width: 272px;
  height: 272px;
}
.lt-gauge svg {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: visible;
}
/* 声呐波纹：只在运行中，从仪表盘向外扩散 */
.lt-ripple {
  position: absolute;
  inset: 14%;
  border-radius: 50%;
  box-shadow: inset 0 0 0 1px rgba(52, 211, 153, 0.35);
  pointer-events: none;
  animation: ltRipple 3.6s ease-out infinite;
}
.lt-ripple:nth-child(2) {
  animation-delay: 1.2s;
}
.lt-ripple:nth-child(3) {
  animation-delay: 2.4s;
}
@keyframes ltRipple {
  0% {
    transform: scale(0.85);
    opacity: 0.9;
  }
  100% {
    transform: scale(1.32);
    opacity: 0;
  }
}
.lt-tick {
  stroke: var(--border-strong);
  stroke-width: 1.2;
  stroke-linecap: round;
  opacity: 0.6;
}
.lt-tick.major {
  stroke-width: 2;
}
.lt-tick.on {
  stroke: #6ee7b7;
  opacity: 0.9;
}
.lt-track {
  fill: none;
  stroke: var(--surface-2);
}
.lt-arc {
  fill: none;
  stroke-linecap: round;
  filter: drop-shadow(0 0 10px rgba(52, 211, 153, 0.55));
  transition: stroke-dasharray 800ms var(--easing);
}
.lt-gauge-c {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}
.lt-pct {
  font-size: 54px;
}
.lt-pct small {
  font-size: 22px;
  letter-spacing: 0;
}
.lt-gauge-label {
  margin-top: 6px;
  font-size: var(--fs-sm);
  letter-spacing: 0.1em;
  color: var(--text-faint);
}
.lt-gauge.is-idle .lt-gauge-label {
  margin-top: 0;
  font-size: var(--fs-md);
}
@media (prefers-reduced-motion: reduce) {
  .lt-strip i.cur {
    animation: none;
    background: #6ee7b7;
    opacity: 0.6;
  }
}
@media (max-width: 767px) {
  /* 手机：计划 → 仪表盘 → 本次运行，居中堆叠 */
  .lt-root {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: none;
    grid-template-areas:
      'head'
      'gauge'
      'foot';
    justify-items: center;
    text-align: center;
    padding: 24px 20px;
  }
  .lt-head {
    align-items: center;
  }
  .lt-foot {
    justify-self: stretch;
    padding-top: 6px;
  }
  .lt-foot > .lt-btn {
    display: flex;
    margin: 0 auto;
  }
  .lt-stats {
    justify-content: center;
  }
  .lt-pill {
    align-self: center;
  }
  .lt-kicker {
    margin-top: 16px;
  }
  .lt-gauge {
    margin: 18px 0;
  }
  .lt-name {
    font-size: 26px;
  }
  .lt-gauge {
    width: 200px;
    height: 200px;
  }
  .lt-pct {
    font-size: 42px;
  }
}
</style>
