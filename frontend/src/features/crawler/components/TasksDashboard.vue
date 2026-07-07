<script setup lang="ts">
// features/crawler/components/TasksDashboard.vue —— 旧版蓝本：static/admin_crawler/src/pages/tasks/dashboard.js + components/heroStatus.js
// 结构：.hero-status#heroStatus + .insights-row > [.insight-trend + .insight-aside]

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import AreaChart from '../charts/AreaChart.vue'
import { useCrawlerStore } from '../store'
import type { DashRange, Task } from '../api'
import { sourceLabel } from '../sourceMap'

const store = useCrawlerStore()
const { dash, tasks } = storeToRefs(store)

interface LiveRun {
  plan_name?: string
  source?: string
  section?: string
  progress_text?: string
  progress_pct?: number
}

function taskStatus(t: Task): string {
  return String(t.healthStatus || t.runStatus || '').toLowerCase()
}

// ── 计数 ─────────────────────────────────────────────────────
const counts = computed(() => {
  const list = tasks.value.items
  const total = list.length
  const enabled = list.filter((t) => t.enabled).length
  const running = list.filter((t) => t.enabled && taskStatus(t) === 'running').length
  const failed = list.filter((t) => t.enabled && taskStatus(t) === 'failed').length
  const healthy = list.filter(
    (t) => t.enabled && ['success', 'ready'].includes(taskStatus(t)),
  ).length
  const idle = list.filter((t) => !t.enabled || taskStatus(t) === 'idle').length
  return { total, enabled, running, failed, healthy, idle }
})

const hsTitle = computed(() => {
  const c = counts.value
  if (c.failed > 0) return { text: `${c.failed} 个任务异常`, cls: 'danger' }
  if (c.enabled === 0 && c.total > 0) return { text: '所有任务闲置', cls: 'warn' }
  if (c.running > 0 && c.healthy === 0) return { text: '系统运行中', cls: '' }
  return { text: '系统正常', cls: '' }
})

// ── Rhythm ────────────────────────────────────────────────────
const rhythmLabel = computed(() => {
  if (dash.value.range === 'day') return '24h 节奏'
  if (dash.value.range === 'week') return '7 天节奏'
  return '30 天节奏'
})

const rhythmBars = computed<Array<{ h: number; cls: string; title: string }>>(() => {
  const rhythm = dash.value.data?.rhythm ?? []
  if (!rhythm.length) return []
  const max = Math.max(1, ...rhythm)
  const now = new Date()
  const range = dash.value.range
  const nowIdx =
    range === 'day' ? now.getHours() : range === 'week' ? now.getDay() : now.getDate() - 1
  return rhythm.map((v, i) => {
    const h = Math.max(2, Math.round((v / max) * 100))
    let cls = 'rhythm-bar'
    if (i === nowIdx) cls += ' now'
    else if (i < nowIdx) cls += ' active'
    else cls += ' future'
    const title =
      range === 'day'
        ? `${String(i).padStart(2, '0')}:00 · ${v} 条`
        : range === 'week'
          ? `${['日', '一', '二', '三', '四', '五', '六'][i]} · ${v} 条`
          : `第 ${i + 1} 天 · ${v} 条`
    return { h, cls, title }
  })
})

// ── Now-running ───────────────────────────────────────────────
const nowRunning = computed(() => {
  const lr = (dash.value.data?.live_run ?? null) as LiveRun | null
  if (!lr) return { target: '暂无运行任务', progressText: '', progressPct: 0 }
  const bits = [lr.plan_name, lr.source, lr.section].filter(Boolean) as string[]
  const pct = Math.max(0, Math.min(100, Number(lr.progress_pct) || 0))
  return {
    target: bits.join(' / ') || '任务运行中',
    progressText: lr.progress_text || '',
    progressPct: pct,
  }
})

// ── Range / View / DB-Source switches ─────────────────────────
const RANGE_OPTIONS = [
  { value: 'day', label: '天' },
  { value: 'week', label: '周' },
  { value: 'month', label: '月' },
]
const VIEW_OPTIONS = [
  { value: 'sections', label: '按板块' },
  { value: 'sources', label: '按来源' },
]
// value 用 canonical source（与 store.dash.dbSource 默认 sehuatang 一致，active 严格相等才命中）；
// section-stock 后端对 canonical 入参兼容。label 走集中 sourceLabel。
const DB_SOURCE_OPTIONS = [
  { value: 'sehuatang', label: sourceLabel('sehuatang') },
  { value: 't66y', label: sourceLabel('t66y') },
  { value: 'x1080x', label: sourceLabel('x1080x') },
  { value: 'all', label: '全部' },
]

function pickRange(v: string): void {
  store.setDashRange(v as DashRange)
}
function pickView(v: string): void {
  store.setDashView(v as 'sections' | 'sources')
}
function pickDbSource(v: string): void {
  store.setDbSource(v)
}

// ── Stack sub ─────────────────────────────────────────────────
const stackSub = computed(() => {
  const rangeLabel =
    dash.value.range === 'day' ? '近 14 天' : dash.value.range === 'week' ? '近 8 周' : '近 6 月'
  return dash.value.view === 'sections'
    ? `${rangeLabel}各来源板块累计贡献`
    : `${rangeLabel}各来源堆叠贡献`
})

// ── Section bars ──────────────────────────────────────────────
const sectionBars = computed(() => {
  const data = dash.value.data?.sections ?? []
  const total = data.reduce((a, b) => a + b.value, 0)
  const max = Math.max(1, ...data.map((s) => s.value))
  return data.map((s, i) => ({
    name: s.name,
    value: s.value,
    valueText: s.value.toLocaleString(),
    width: Number(((s.value / max) * 100).toFixed(1)),
    pct: total > 0 ? Math.round((s.value / total) * 100) : 0,
    cls: i === 0 ? 'top1' : s.value === 0 ? 'dim' : '',
  }))
})

// ── Health donut ──────────────────────────────────────────────
const healthSummary = computed(() => {
  const list = tasks.value.items
  const ok = list.filter((t) => {
    const s = taskStatus(t)
    const hasShared = Boolean(t.healthStatus || t.runStatus)
    return t.enabled && (['success', 'ready'].includes(s) || (!hasShared && t.lastOk))
  }).length
  const warn = list.filter((t) => t.enabled && taskStatus(t) === 'running').length
  const err = list.filter((t) => t.enabled && taskStatus(t) === 'failed').length
  const idle = list.filter((t) => !t.enabled || taskStatus(t) === 'idle').length
  const total = Math.max(1, list.length)

  const segments = [
    { value: ok, color: '#22c55e' },
    { value: warn, color: '#f59e0b' },
    { value: err, color: '#ef4444' },
    { value: idle, color: 'rgba(255,255,255,0.18)' },
  ].filter((seg) => seg.value > 0)

  const cx = 39
  const cy = 39
  const r = 28
  let cum = 0
  const paths = segments.map((seg) => {
    const deg = (seg.value / total) * 360
    const path = arcPath(cx, cy, r, cum, cum + Math.max(0.5, deg - 0.6))
    cum += deg
    return { path, color: seg.color }
  })

  return { ok, warn, err, idle, total: list.length, paths }
})

function polar(cx: number, cy: number, r: number, deg: number): [number, number] {
  const a = ((deg - 90) * Math.PI) / 180
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)]
}
function arcPath(cx: number, cy: number, r: number, sd: number, ed: number): string {
  const [sx, sy] = polar(cx, cy, r, sd)
  const [ex, ey] = polar(cx, cy, r, ed)
  const large = ed - sd > 180 ? 1 : 0
  return `M${sx.toFixed(2)} ${sy.toFixed(2)} A${r} ${r} 0 ${large} 1 ${ex.toFixed(2)} ${ey.toFixed(2)}`
}

// ── DB Stock mini ─────────────────────────────────────────────
const dbStockRows = computed(() => {
  const data = dash.value.dbStock
  const max = Math.max(1, ...data.map((it) => it.value))
  const total = data.reduce((a, b) => a + b.value, 0)
  return data.map((it) => {
    const pct = total > 0 ? Math.round((it.value / total) * 100) : 0
    const width = Math.round((it.value / max) * 100)
    return {
      name: it.name,
      value: it.value,
      valueText: it.value.toLocaleString(),
      pct,
      width,
      color: it.color || '#7dd3fc',
      title: `${it.name}: ${it.value.toLocaleString()} (${pct}%)`,
    }
  })
})

// ── Lifecycle ─────────────────────────────────────────────────
onMounted(() => {
  void store.loadDashboard()
  void store.loadDbStock()
})
</script>

<template>
  <!-- ── HERO LIVE STATUS 条 ─────────────────────────────────── -->
  <section class="hero-status" id="heroStatus" aria-label="任务系统实时状态">
    <div class="hero-status-bg" aria-hidden="true"></div>
    <div class="hero-status-content">
      <div class="hero-status-left">
        <div class="live-indicator" aria-label="实时数据">
          <span class="live-dot" aria-hidden="true"></span>
          <span class="live-text">LIVE</span>
        </div>
        <div class="status-block">
          <h1 class="status-title" id="hsTitle" :class="hsTitle.cls">{{ hsTitle.text }}</h1>
          <div class="status-inline-metrics" role="group" aria-label="任务状态计数">
            <span class="sim-item"
              ><b id="hsTotal">{{ counts.total }}</b> 任务</span
            >
            <span class="sim-divider" aria-hidden="true"></span>
            <span class="sim-item ok"
              ><b id="hsHealthy">{{ counts.healthy }}</b> 健康</span
            >
            <span class="sim-divider" aria-hidden="true"></span>
            <span class="sim-item warn"
              ><b id="hsIdle">{{ counts.idle }}</b> 闲置</span
            >
            <span class="sim-divider" aria-hidden="true"></span>
            <span class="sim-item err"
              ><b id="hsFailed">{{ counts.failed }}</b> 失败</span
            >
          </div>
        </div>
      </div>

      <div class="hero-status-right">
        <div class="now-running" id="hsNowRunning">
          <span class="nr-label">现在抓取</span>
          <span class="nr-target" id="hsTarget">{{ nowRunning.target }}</span>
          <span class="nr-progress-text" id="hsProgressText">{{ nowRunning.progressText }}</span>
          <span class="nr-progress-track" aria-hidden="true">
            <span
              class="nr-progress-fill"
              id="hsProgressFill"
              :style="{ transform: `scaleX(${nowRunning.progressPct / 100})` }"
            ></span>
          </span>
        </div>
        <div class="rhythm-axis">
          <div class="rhythm-label">
            <span class="rhythm-text" id="rhythmLabel">{{ rhythmLabel }}</span>
            <div class="range-switch range-switch-sm" id="taskRange" aria-label="时间范围">
              <button
                v-for="opt in RANGE_OPTIONS"
                :key="opt.value"
                type="button"
                class="range-btn"
                :class="{ active: dash.range === opt.value }"
                :data-range="opt.value"
                @click="pickRange(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>
          <div class="rhythm-bars" id="hsRhythm" aria-hidden="true">
            <span
              v-for="(b, i) in rhythmBars"
              :key="i"
              :class="b.cls"
              :style="{ height: b.h + '%' }"
              :title="b.title"
            ></span>
          </div>
        </div>
      </div>
    </div>
  </section>

  <!-- ── INSIGHTS 行 ───────────────────────────────────────────── -->
  <div class="insights-row">
    <div class="chart-card insight-trend">
      <div class="chart-head chart-head-row">
        <div class="chart-head-text">
          <h2>来源贡献趋势</h2>
          <p class="chart-sub" id="stackSub">{{ stackSub }}</p>
        </div>
        <div class="range-switch range-switch-sm" id="sourceView" aria-label="视图切换">
          <button
            v-for="opt in VIEW_OPTIONS"
            :key="opt.value"
            type="button"
            class="range-btn"
            :class="{ active: dash.view === opt.value }"
            :data-view="opt.value"
            @click="pickView(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div
        class="section-bars"
        id="sectionBars"
        :style="{ display: dash.view === 'sections' ? '' : 'none' }"
      >
        <div v-for="(row, i) in sectionBars" :key="i" class="sb-row" :class="row.cls">
          <span class="sb-name" :title="row.name">{{ row.name }}</span>
          <span class="sb-bar"
            ><span class="sb-fill" :style="{ transform: `scaleX(${row.width / 100})` }"></span
          ></span>
          <span class="sb-val">{{ row.valueText }}</span>
          <span class="sb-pct">{{ row.pct }}%</span>
        </div>
      </div>

      <div
        class="area-chart"
        id="areaChart"
        :style="{ display: dash.view === 'sources' ? '' : 'none' }"
      >
        <AreaChart
          v-if="dash.view === 'sources'"
          :daily="dash.data?.daily ?? []"
          :range="dash.range"
        />
      </div>

      <div
        class="chart-legend"
        id="stackLegend"
        :style="{ display: dash.view === 'sources' ? '' : 'none' }"
      >
        <span class="lg-item" data-key="sht"
          ><span class="dot" style="background: #ff6b35"></span>{{ sourceLabel('sht') }}</span
        >
        <span class="lg-item" data-key="t66y"
          ><span class="dot" style="background: #ffba08"></span>{{ sourceLabel('t66y') }}</span
        >
        <span class="lg-item" data-key="x1080x"
          ><span class="dot" style="background: #a855f7"></span>{{ sourceLabel('x1080x') }}</span
        >
      </div>
    </div>

    <div class="chart-card insight-aside">
      <div class="aside-section">
        <div class="aside-head">
          <h3>任务健康</h3>
        </div>
        <div class="health-summary" id="healthSummary">
          <div class="health-mini-donut">
            <svg viewBox="0 0 78 78" role="img" aria-label="任务健康分布">
              <circle
                cx="39"
                cy="39"
                r="28"
                stroke="rgba(255,255,255,0.05)"
                stroke-width="8"
                fill="none"
              />
              <path
                v-for="(p, i) in healthSummary.paths"
                :key="i"
                :d="p.path"
                :stroke="p.color"
                stroke-width="8"
                fill="none"
              />
            </svg>
            <div class="health-mini-center">
              <div class="num">{{ healthSummary.ok }}/{{ healthSummary.total }}</div>
              <div class="lbl">健康</div>
            </div>
          </div>
          <div class="health-counts">
            <div class="hc-item ok">
              <b>{{ healthSummary.ok }}</b> 健康
            </div>
            <div class="hc-item err">
              <b>{{ healthSummary.err }}</b> 失败
            </div>
            <div class="hc-item idle">
              <b>{{ healthSummary.idle }}</b> 未启用
            </div>
            <div class="hc-item warn">
              <b>{{ healthSummary.warn }}</b> 告警
            </div>
          </div>
        </div>
      </div>

      <div class="aside-divider" aria-hidden="true"></div>

      <div class="aside-section">
        <div class="aside-head">
          <h3>数据库板块库存</h3>
          <div class="range-switch range-switch-sm" id="dbSourceSwitch" data-test="db-source-switch" aria-label="来源切换">
            <button
              v-for="opt in DB_SOURCE_OPTIONS"
              :key="opt.value"
              type="button"
              class="range-btn"
              :class="{ active: dash.dbSource === opt.value }"
              :data-source="opt.value"
              @click="pickDbSource(opt.value)"
            >
              {{ opt.label }}
            </button>
          </div>
        </div>
        <div class="db-stock-mini" id="dbStockMini">
          <div v-for="(row, i) in dbStockRows" :key="i" class="dsm-row" :title="row.title">
            <span class="dsm-name">{{ row.name }}</span>
            <span class="dsm-track">
              <span
                class="dsm-fill"
                :style="{ transform: `scaleX(${row.width / 100})`, background: row.color }"
              ></span>
            </span>
            <span class="dsm-val"
              >{{ row.valueText }}<small>{{ row.pct }}%</small></span
            >
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Mission Control Hero LIVE 状态条私有样式（原 crawler.css tasks-hero 段迁入，去 .legacy-page-crawler 前缀）。
   全部 class 仅 TasksDashboard 消费；.live-indicator / .live-dot 为 crawler 私有 override
   （8px / scale 脉冲，区别于 shell.css 全局 6px / box-shadow 脉冲）——本块 scoped 特异性胜出。
   @keyframes livePulse / rhythmNow 随用随迁（Vue scoped 同块改名 keyframe 与 animation 引用，
   本地 livePulse 不污染 shell.css 全局同名 keyframe）。
   :root[data-theme='light'] 祖先选择器保留（scoped 把 data-v 加在末段元素上，命中正常）。
   留全局：.poster-quick 等横切层不涉及；玻璃态 backdrop-filter 由 .hero-status 自带（非横切层共享）。 */
/* ========== Hero LIVE 状态条 ========== */
.hero-status {
  position: relative;
  margin-bottom: 18px;
  padding: 16px 22px;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--accent) 5%, transparent), color-mix(in srgb, var(--accent-2) 3%, transparent)), var(--glass-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-lg);
  overflow: hidden;
}
.hero-status-bg {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(800px 240px at 0% 50%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 60%),
    radial-gradient(600px 200px at 100% 50%, color-mix(in srgb, var(--accent-2) 6%, transparent), transparent 55%);
  pointer-events: none;
}
.hero-status-content {
  position: relative;
  display: grid;
  grid-template-columns: minmax(280px, auto) minmax(0, 1fr);
  gap: 24px;
  align-items: center;
}
.hero-status-left {
  display: flex;
  align-items: center;
  gap: 16px;
  min-width: 0;
}
/* LIVE 标 */
.live-indicator {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px 4px 8px;
  background: rgba(34, 197, 94, 0.14);
  border: 1px solid rgba(34, 197, 94, 0.4);
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 700;
  letter-spacing: 0.6px;
  color: var(--state-success);
  flex-shrink: 0;
}
.live-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #22c55e;
  box-shadow: 0 0 6px rgba(34, 197, 94, 0.7);
  animation: livePulse 2s ease-in-out infinite;
}
@keyframes livePulse {
  0%,
  100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.25);
    opacity: 0.6;
  }
}
/* 状态标题 + 内联指标 */
.status-block {
  min-width: 0;
}
.status-title {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.3px;
  line-height: 1.15;
  background: linear-gradient(135deg, #fff 0%, #d6d6da 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
:root[data-theme='light'] .status-title {
  background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
  -webkit-background-clip: text;
  background-clip: text;
}
.status-title.danger {
  background: linear-gradient(135deg, #f87171 0%, #ef4444 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
.status-title.warn {
  background: linear-gradient(135deg, #fbbf24 0%, #f59e0b 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
.status-inline-metrics {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 4px;
  font-size: var(--fs-sm);
  color: var(--muted);
  flex-wrap: wrap;
}
.sim-item {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.sim-item b {
  color: var(--text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  font-size: var(--fs-base);
}
.sim-item.ok b {
  color: var(--state-success);
}
.sim-item.err b {
  color: var(--state-error);
}
.sim-item.warn b {
  color: var(--faint);
}
.sim-divider {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--faint);
  opacity: 0.5;
}
/* 右半：当前抓取 + 节奏轴 */
.hero-status-right {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.now-running {
  display: grid;
  grid-template-columns: auto 1fr auto auto;
  align-items: center;
  gap: 10px 12px;
  padding: 10px 14px;
  background: color-mix(in srgb, var(--accent) 6%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 22%, transparent);
  border-radius: var(--radius-md);
}
.nr-label {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.6px;
  text-transform: uppercase;
  color: var(--accent-text);
  flex-shrink: 0;
}
.nr-target {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  font-family: 'SF Mono', ui-monospace, Menlo, monospace;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.nr-progress-text {
  font-size: var(--fs-xs);
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}
.nr-progress-track {
  width: 120px;
  height: 4px;
  background: rgba(255, 255, 255, 0.08);
  border-radius: 2px;
  overflow: hidden;
  position: relative;
  flex-shrink: 0;
}
:root[data-theme='light'] .nr-progress-track {
  background: rgba(15, 23, 42, 0.08);
}
.nr-progress-fill {
  position: absolute;
  inset: 0 auto 0 0;
  width: 100%;
  transform-origin: left center;
  transform: scaleX(0);
  border-radius: 2px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 40%, transparent);
  transition: transform 800ms cubic-bezier(0.4, 0, 0.2, 1);
}
/* 节奏轴 */
.rhythm-axis {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rhythm-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.rhythm-text {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.6px;
  text-transform: uppercase;
  color: var(--faint);
}
.rhythm-bars {
  display: flex;
  align-items: flex-end;
  height: 26px;
  gap: 2px;
}
.rhythm-bar {
  flex: 1;
  min-height: 2px;
  background: rgba(255, 255, 255, 0.1);
  border-radius: 1.5px;
  transition:
    opacity var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
:root[data-theme='light'] .rhythm-bar {
  background: rgba(15, 23, 42, 0.1);
}
.rhythm-bar.active {
  background: linear-gradient(180deg, var(--accent), var(--accent2));
  opacity: 0.85;
}
.rhythm-bar.now {
  background: linear-gradient(180deg, var(--accent), var(--accent2));
  box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 60%, transparent);
  animation: rhythmNow 1.4s ease-in-out infinite;
}
@keyframes rhythmNow {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}
.rhythm-bar.future {
  opacity: 0.3;
}
/* 窄屏：hero 内容堆叠 */
@media (max-width: 880px) {
  .hero-status-content {
    grid-template-columns: 1fr;
    gap: 14px;
  }
  .now-running {
    grid-template-columns: auto 1fr;
    grid-template-rows: auto auto;
  }
  .nr-progress-text {
    grid-column: 1;
  }
  .nr-progress-track {
    width: 100%;
    grid-column: 2;
  }
}
/* ========== 2. Insights row（原 crawler.css tasks-insights 段迁入，去 .legacy-page-crawler 前缀）==========
   insights-row / insight-trend|aside / aside-* / health-* / hc-item / db-stock-mini / dsm-* 全部仅 TasksDashboard 消费；
   .insight-trend|.insight-aside 的 .chart-card 容器骨架仍由 crawler.css charts 段全局提供（多组件共享）。 */
.insights-row {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: 14px;
  margin-bottom: 18px;
}
.insight-trend {
  padding: 18px 20px;
}
.insight-aside {
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
}
.aside-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.aside-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.aside-head h3 {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
}
.aside-divider {
  height: 1px;
  background: var(--border);
  margin: 14px 0;
}
/* 任务健康 mini donut + counts */
.health-summary {
  display: grid;
  grid-template-columns: 78px 1fr;
  gap: 14px;
  align-items: center;
}
.health-mini-donut {
  width: 78px;
  height: 78px;
  position: relative;
}
.health-mini-donut svg {
  width: 100%;
  height: 100%;
  display: block;
  transform: rotate(-90deg);
}
.health-mini-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  line-height: 1;
}
.health-mini-center .num {
  font-size: 20px;
  font-weight: 700;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.health-mini-center .lbl {
  font-size: 9px;
  color: var(--faint);
  margin-top: 2px;
  text-transform: uppercase;
  letter-spacing: 0.4px;
}
.health-counts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 14px;
}
.hc-item {
  display: flex;
  align-items: baseline;
  gap: 5px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.hc-item b {
  font-size: var(--fs-md);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.hc-item.ok b {
  color: var(--state-success);
}
.hc-item.warn b {
  color: var(--state-warning);
}
.hc-item.err b {
  color: var(--state-error);
}
.hc-item.idle b {
  color: var(--faint);
}
/* 数据库板块库存 mini bars（不再用 donut） */
.db-stock-mini {
  display: flex;
  flex-direction: column;
  gap: 7px;
  max-height: 260px;
  overflow-y: auto;
  padding-right: 4px;
}
.db-stock-mini::-webkit-scrollbar {
  width: 4px;
}
.db-stock-mini::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.08);
  border-radius: 2px;
}
.dsm-row {
  display: grid;
  grid-template-columns: minmax(60px, auto) minmax(0, 1fr) 56px;
  align-items: center;
  gap: 10px;
  font-size: var(--fs-sm);
}
.dsm-name {
  color: var(--text);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dsm-track {
  height: 6px;
  background: rgba(255, 255, 255, 0.05);
  border-radius: 3px;
  overflow: hidden;
  position: relative;
}
:root[data-theme='light'] .dsm-track {
  background: rgba(15, 23, 42, 0.06);
}
.dsm-fill {
  position: absolute;
  inset: 0 auto 0 0;
  width: 100%;
  transform-origin: left center;
  transform: scaleX(0);
  border-radius: 3px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  transition: transform 360ms var(--easing);
}
.dsm-val {
  text-align: right;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.dsm-val small {
  color: var(--faint);
  font-size: 10px;
  font-weight: 500;
  margin-left: 2px;
}
/* 窄屏：insight row 单列 */
@media (max-width: 1100px) {
  .insights-row {
    grid-template-columns: 1fr;
  }
}

/* charts.css —— TasksDashboard 独占图表私有样式（从 crawler.css 迁入）
   .chart-head-row|text / .section-bars / .sb-*（横向条形排行）。
   跨组件共享的 .range-switch* / .chart-card|head|sub|legend 保留全局。 */
.chart-head-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.chart-head-text {
  min-width: 0;
}

/* ============ Section Bars (横向条形排行) ============ */
.section-bars {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 4px 0 2px;
}
.sb-row {
  display: grid;
  grid-template-columns: 88px 1fr 44px 36px;
  align-items: center;
  gap: 12px;
  font-size: var(--fs-sm);
  transition: transform var(--motion-fast) var(--easing);
}
.sb-row:hover {
  transform: translateX(2px);
}
.sb-name {
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
}
.sb-bar {
  height: 14px;
  background: rgba(255, 255, 255, 0.05);
  border-radius: 7px;
  position: relative;
  overflow: hidden;
}
.sb-fill {
  position: absolute;
  inset: 0 auto 0 0;
  width: 100%;
  transform-origin: left center;
  transform: scaleX(0);
  border-radius: 7px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  transition: transform 360ms var(--easing);
  box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 30%, transparent);
}
.sb-row.dim .sb-fill {
  background: rgba(255, 255, 255, 0.18);
  box-shadow: none;
}
.sb-row.top1 .sb-fill {
  background: linear-gradient(90deg, var(--accent), var(--accent-2));
}
.sb-val {
  text-align: right;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.sb-pct {
  text-align: right;
  color: var(--faint);
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
}
/* range-switch 时间范围切换 + chart-card/legend 图表容器私有样式（从 crawler.css charts 段迁入）。
   :root[data-theme=light] .range-switch 变体 scoped 后 data-v 落在 .range-switch 上、:root 祖先保留。
   .chart-card 的 prefers-reduced-transparency backdrop 关闭仍由 crawler.css line-72 全局横切组提供。 */
.range-switch {
  position: relative;
  display: inline-flex;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 3px;
  gap: 2px;
}
:root[data-theme='light'] .range-switch {
  background: rgba(15, 23, 42, 0.04);
} /* —— 滑动高亮条：JS 计算 left/width，CSS 负责渐变 + 过渡 */
.range-btn {
  position: relative;
  z-index: 1;
  padding: 8px 14px;
  min-height: 32px;
  font-size: var(--fs-sm);
  color: var(--muted);
  border-radius: var(--radius-pill);
  background: transparent;
  box-shadow: none;
  transition: color var(--motion-fast) var(--easing);
}
.range-btn::after {
  content: '';
  position: absolute;
  inset: -6px;
}
.range-btn:hover {
  color: var(--text);
}
.range-btn.active {
  color: var(--text-on-accent);
  background: transparent;
  box-shadow: none;
} /* 兜底：若 JS 没初始化（首屏闪烁前），退回原来的 active 渐变背景 */
.range-switch:not([data-enhanced]) .range-btn.active {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  box-shadow: 0 2px 8px var(--accent-glow);
}

.chart-card {
  background: var(--glass-bg);
  backdrop-filter: blur(12px);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 18px 20px;
}
.chart-head {
  margin-bottom: 16px;
}
.chart-head h2 {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
  margin-bottom: 4px;
}
.chart-sub {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.chart-legend {
  display: flex;
  gap: 18px;
  margin-top: 14px;
  flex-wrap: wrap;
  justify-content: center;
}
.chart-legend .lg-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--muted);
} /* legend dot 默认实色 */
.chart-legend .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
} /* legend pattern：与 stack-seg 的非颜色冗余对齐 */
.chart-legend .lg-item[data-key='t66y'] .dot {
  background:
    repeating-linear-gradient(135deg, rgba(0, 0, 0, 0.25) 0 1.5px, transparent 1.5px 3px), var(--accent-2) !important;
}
.chart-legend .lg-item[data-key='x1080x'] .dot {
  background:
    radial-gradient(rgba(255, 255, 255, 0.45) 0.6px, transparent 0.9px) 0 0/2.5px 2.5px,
    #a855f7 !important;
}

.range-switch-sm {
  padding: 2px;
}
.range-switch-sm .range-btn {
  padding: 4px 10px;
  font-size: var(--fs-xs);
}
</style>
