<script setup lang="ts">
// features/crawler/components/TasksDashboard.vue —— 旧版蓝本：static/admin_crawler/src/pages/tasks/dashboard.js + components/heroStatus.js
// 结构：.hero-status#heroStatus + .insights-row > [.insight-trend + .insight-aside]

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import AreaChart from '../charts/AreaChart.vue'
import { useCrawlerStore } from '../store'
import type { DashRange, Task } from '../api'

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
const DB_SOURCE_OPTIONS = [
  { value: 'sht', label: 'sht' },
  { value: 't66y', label: 't66y' },
  { value: 'x1080x', label: 'x1080x' },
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
              :style="{ width: nowRunning.progressPct + '%' }"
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
          <h3>来源贡献趋势</h3>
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
            ><span class="sb-fill" :style="{ width: row.width + '%' }"></span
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
          ><span class="dot" style="background: #ff6b35"></span>sehuatang</span
        >
        <span class="lg-item" data-key="t66y"
          ><span class="dot" style="background: #ffba08"></span>t66y</span
        >
        <span class="lg-item" data-key="x1080x"
          ><span class="dot" style="background: #a855f7"></span>x1080x</span
        >
      </div>
    </div>

    <div class="chart-card insight-aside">
      <div class="aside-section">
        <div class="aside-head">
          <h4>任务健康</h4>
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
          <h4>数据库板块库存</h4>
          <div class="range-switch range-switch-sm" id="dbSourceSwitch" aria-label="来源切换">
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
                :style="{ width: row.width + '%', background: row.color }"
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
