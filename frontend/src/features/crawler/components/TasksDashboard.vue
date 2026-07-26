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
  const range = dash.value.range
  // 空数据时给一排扁平占位柱（按 range 定数量），避免节奏图整块空白，
  // 与 AreaChart 空态骨架一致：宁可显"静默基线"也不留空洞。
  if (!rhythm.length) {
    const n = range === 'day' ? 24 : range === 'week' ? 7 : 30
    return Array.from({ length: n }, () => ({ h: 6, cls: 'rhythm-bar placeholder', title: '' }))
  }
  const max = Math.max(1, ...rhythm)
  const now = new Date()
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
function pickDbSource(v: string): void {
  store.setDbSource(v)
}

// ── Stack sub ─────────────────────────────────────────────────
const stackSub = computed(() => {
  const rangeLabel =
    dash.value.range === 'day' ? '近 14 天' : dash.value.range === 'week' ? '近 8 周' : '近 6 月'
  return `${rangeLabel}各来源堆叠贡献`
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

// ── DB Stock donut ────────────────────────────────────────────
// 设计稿蓝本：甜甜圈环（中心总量）+ 彩色图例条。每板块循环取色（后端带 color 用后端的，
// 否则按排名循环取调色板），与旧设计 mock/stats COLORS 一致。全量展示、按量降序。
const DB_STOCK_PALETTE = [
  '#ff6b35',
  '#ffba08',
  '#f59e0b',
  '#a855f7',
  '#3b82f6',
  '#22c55e',
  '#ec4899',
  '#06b6d4',
]
const dbStockTotal = computed(() => dash.value.dbStock.reduce((a, b) => a + b.value, 0))
const dbStockTotalText = computed(() => dbStockTotal.value.toLocaleString())
const dbStockRows = computed(() => {
  const total = dbStockTotal.value
  const sorted = dash.value.dbStock.slice().sort((a, b) => b.value - a.value)
  return sorted.map((it, i) => {
    const pct = total > 0 ? Math.round((it.value / total) * 100) : 0
    const color = it.color || DB_STOCK_PALETTE[i % DB_STOCK_PALETTE.length]
    return {
      name: it.name,
      value: it.value,
      valueText: it.value.toLocaleString(),
      pct,
      color,
      title: `${it.name}: ${it.value.toLocaleString()} (${pct}%)`,
    }
  })
})
// 甜甜圈弧段：cx/cy/r=90/90/70（viewBox 180），每段间留 0.4° 缝；复用 arcPath（起点在顶部）。
const dbStockSegs = computed(() => {
  const total = dbStockTotal.value
  if (total <= 0) return []
  let cum = 0
  return dbStockRows.value
    .map((row) => {
      const deg = (row.value / total) * 360
      const path = deg > 0.4 ? arcPath(90, 90, 70, cum, cum + deg - 0.4) : ''
      cum += deg
      return { path, color: row.color }
    })
    .filter((s) => s.path)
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
              ><b id="hsTotal">{{ counts.total }}</b><span class="sim-label">任务</span></span
            >
            <span class="sim-item ok"
              ><b id="hsHealthy">{{ counts.healthy }}</b><span class="sim-label">健康</span></span
            >
            <span class="sim-item warn"
              ><b id="hsIdle">{{ counts.idle }}</b><span class="sim-label">闲置</span></span
            >
            <span class="sim-item err"
              ><b id="hsFailed">{{ counts.failed }}</b><span class="sim-label">失败</span></span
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
      <div class="chart-head chart-head-legend">
        <div class="chart-head-text">
          <h2>来源贡献趋势</h2>
          <p class="chart-sub" id="stackSub">{{ stackSub }}</p>
        </div>
        <div class="chart-legend" id="stackLegend">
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

      <div class="area-chart" id="areaChart">
        <AreaChart :daily="dash.data?.daily ?? []" :range="dash.range" />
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
        <div class="db-stock-donut" id="dbStockMini">
          <div class="donut-center">
            <svg class="donut-svg" viewBox="0 0 180 180" role="img" aria-label="数据库板块库存分布">
              <circle
                cx="90"
                cy="90"
                r="70"
                stroke="rgba(255,255,255,0.04)"
                stroke-width="18"
                fill="none"
              />
              <path
                v-for="(seg, i) in dbStockSegs"
                :key="i"
                :d="seg.path"
                :stroke="seg.color"
                stroke-width="18"
                fill="none"
                stroke-linecap="butt"
              />
            </svg>
            <div class="center-num">
              <div class="num">{{ dbStockTotalText }}</div>
              <div class="lbl">总条数</div>
            </div>
          </div>
          <div class="donut-legend">
            <div v-for="(row, i) in dbStockRows" :key="i" class="dl-item" :title="row.title">
              <span class="dl-dot" :style="{ background: row.color, color: row.color }"></span>
              <span class="dl-name">{{ row.name }}</span>
              <span class="dl-track"
                ><span
                  class="dl-fill"
                  :style="{ width: `${row.pct}%`, background: row.color }"
                ></span
              ></span>
              <span class="dl-val">{{ row.valueText }}</span>
              <span class="dl-pct">{{ row.pct }}%</span>
            </div>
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
  padding: 18px 22px;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--accent) 14%, transparent), color-mix(in srgb, var(--accent-2) 8%, transparent) 55%, transparent), var(--glass-bg);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid color-mix(in srgb, var(--accent) 26%, var(--border-strong));
  border-radius: var(--radius-lg);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.06),
    0 8px 30px rgba(0, 0, 0, 0.25);
  overflow: hidden;
}
/* HUD 顶部扫描线：一条 accent 光带贴着卡片上沿并缓慢流动，强化“仪表盘/终端”科技感。 */
.hero-status::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 2px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--accent) 90%, transparent) 30%, color-mix(in srgb, var(--accent-2) 90%, transparent) 70%, transparent);
  background-size: 220% 100%;
  box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 55%, transparent);
  opacity: 0.95;
  pointer-events: none;
  animation: heroScan 5s linear infinite;
}
@keyframes heroScan {
  0% {
    background-position: 120% 0;
  }
  100% {
    background-position: -120% 0;
  }
}
.hero-status-bg {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(760px 260px at 0% 40%, color-mix(in srgb, var(--accent) 18%, transparent), transparent 62%),
    radial-gradient(620px 220px at 100% 60%, color-mix(in srgb, var(--accent-2) 14%, transparent), transparent 58%),
    repeating-linear-gradient(90deg, rgba(255, 255, 255, 0.045) 0 1px, transparent 1px 34px),
    repeating-linear-gradient(0deg, rgba(255, 255, 255, 0.045) 0 1px, transparent 1px 34px);
  pointer-events: none;
}
:root[data-theme='light'] .hero-status-bg {
  background:
    radial-gradient(760px 260px at 0% 40%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 62%),
    radial-gradient(620px 220px at 100% 60%, color-mix(in srgb, var(--accent-2) 10%, transparent), transparent 58%),
    repeating-linear-gradient(90deg, rgba(15, 23, 42, 0.05) 0 1px, transparent 1px 34px),
    repeating-linear-gradient(0deg, rgba(15, 23, 42, 0.05) 0 1px, transparent 1px 34px);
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
  gap: 8px;
  margin-top: 8px;
  font-size: var(--fs-sm);
  color: var(--muted);
  flex-wrap: wrap;
}
/* 计数胶囊：数字在前（状态色 + 发光），标签在后（弱化），描边玻璃底——终端 HUD 计数器观感。 */
.sim-item {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 3px 9px 3px 8px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  transition:
    border-color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
:root[data-theme='light'] .sim-item {
  background: rgba(15, 23, 42, 0.03);
}
.sim-item:hover {
  border-color: var(--border-strong);
  background: rgba(255, 255, 255, 0.05);
}
.sim-item b {
  color: var(--text);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  font-size: var(--fs-md);
  line-height: 1;
}
.sim-label {
  font-size: var(--fs-xs);
  color: var(--faint);
}
.sim-item.ok {
  border-color: color-mix(in srgb, var(--state-success) 45%, transparent);
  background: color-mix(in srgb, var(--state-success) 16%, transparent);
  box-shadow:
    inset 0 0 12px color-mix(in srgb, var(--state-success) 12%, transparent),
    0 0 10px color-mix(in srgb, var(--state-success) 14%, transparent);
}
.sim-item.ok b {
  color: var(--state-success);
  text-shadow: 0 0 12px color-mix(in srgb, var(--state-success) 60%, transparent);
}
.sim-item.err {
  border-color: color-mix(in srgb, var(--state-error) 45%, transparent);
  background: color-mix(in srgb, var(--state-error) 16%, transparent);
  box-shadow:
    inset 0 0 12px color-mix(in srgb, var(--state-error) 12%, transparent),
    0 0 10px color-mix(in srgb, var(--state-error) 14%, transparent);
}
.sim-item.err b {
  color: var(--state-error);
  text-shadow: 0 0 12px color-mix(in srgb, var(--state-error) 60%, transparent);
}
.sim-item.warn {
  border-color: color-mix(in srgb, var(--state-warning) 40%, transparent);
  background: color-mix(in srgb, var(--state-warning) 14%, transparent);
}
.sim-item.warn b {
  color: var(--state-warning);
  text-shadow: 0 0 12px color-mix(in srgb, var(--state-warning) 55%, transparent);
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
  height: 5px;
  background: rgba(255, 255, 255, 0.08);
  border-radius: 3px;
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
  border-radius: 3px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 40%, transparent);
  transition: transform 800ms cubic-bezier(0.4, 0, 0.2, 1);
}
/* 流光扫过：运行进度条上一束高光循环平移，强化“数据在动”的科技感。 */
.nr-progress-fill::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.55), transparent);
  transform: translateX(-100%);
  animation: nrShimmer 1.8s ease-in-out infinite;
}
@keyframes nrShimmer {
  0% {
    transform: translateX(-100%);
  }
  60%,
  100% {
    transform: translateX(100%);
  }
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
/* 空数据占位柱：极淡静默基线，比 future 更弱，只提供"骨架"轮廓 */
.rhythm-bar.placeholder {
  opacity: 0.16;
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
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
  gap: 14px;
  margin-bottom: 18px;
}
.insight-trend {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
}
/* 面积图外层撑满卡片剩余高度：左卡被右卡（健康环+库存列表）撑高时，图跟着长高，
   不再在 x 轴下方留大片空白。min-height 保底，避免右卡很矮时图被压扁。
   内层 AreaChart 根高度改 100% 填满本包裹（见 AreaChart.vue）。 */
#areaChart {
  flex: 1;
  min-height: 260px;
  display: flex;
}
.insight-aside {
  padding: 18px 20px;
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
/* section 标题左侧 accent 竖条：HUD 分组标识，弱化“纯文字标题”的平淡感。 */
.aside-head h3 {
  position: relative;
  padding-left: 10px;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
}
.aside-head h3::before {
  content: '';
  position: absolute;
  left: 0;
  top: 50%;
  transform: translateY(-50%);
  width: 3px;
  height: 13px;
  border-radius: 2px;
  background: linear-gradient(180deg, var(--accent), var(--accent2));
  box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 55%, transparent);
}
.aside-divider {
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--border-strong) 20%, var(--border-strong) 80%, transparent);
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
  text-shadow: 0 0 12px color-mix(in srgb, var(--state-success) 30%, transparent);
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
  gap: 8px;
}
/* 健康计数与 hero 计数胶囊同一套 HUD 语言：数字在前发光、标签弱化、描边玻璃底。 */
.hc-item {
  display: flex;
  align-items: baseline;
  gap: 5px;
  padding: 4px 9px;
  font-size: var(--fs-xs);
  color: var(--faint);
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
:root[data-theme='light'] .hc-item {
  background: rgba(15, 23, 42, 0.03);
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
/* 数据库板块库存：甜甜圈环（中心总量）+ 彩色图例条（设计稿蓝本 donut）。
   环在上、图例在下的纵向布局，适配 aside 窄栏。 */
.db-stock-donut {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}
.donut-center {
  position: relative;
  width: 160px;
  height: 160px;
  flex-shrink: 0;
}
.donut-svg {
  width: 160px;
  height: 160px;
  display: block;
  filter: drop-shadow(0 0 14px rgba(255, 107, 53, 0.18));
}
.donut-center .center-num {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}
.donut-center .center-num .num {
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.4px;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
}
.donut-center .center-num .lbl {
  margin-top: 4px;
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--faint);
}
.donut-legend {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  min-width: 0;
  max-height: 220px;
  overflow-y: auto;
  padding-right: 4px;
}
.donut-legend::-webkit-scrollbar {
  width: 4px;
}
.donut-legend::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.08);
  border-radius: 2px;
}
.dl-item {
  display: grid;
  grid-template-columns: 10px minmax(56px, auto) minmax(40px, 1fr) auto auto;
  align-items: center;
  gap: 10px;
  padding: 5px 8px;
  border-radius: 8px;
  font-size: var(--fs-sm);
  transition: background var(--motion-fast) var(--easing);
}
.dl-item:hover {
  background: rgba(255, 255, 255, 0.04);
}
:root[data-theme='light'] .dl-item:hover {
  background: rgba(15, 23, 42, 0.04);
}
.dl-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  box-shadow: 0 0 6px currentColor;
  flex-shrink: 0;
}
.dl-name {
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
}
.dl-track {
  height: 6px;
  background: rgba(255, 255, 255, 0.05);
  border-radius: 3px;
  overflow: hidden;
  position: relative;
}
:root[data-theme='light'] .dl-track {
  background: rgba(15, 23, 42, 0.06);
}
.dl-fill {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: 3px;
  transition:
    width 360ms var(--easing),
    opacity var(--motion-fast) var(--easing);
}
.dl-val {
  text-align: right;
  color: var(--text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.dl-pct {
  text-align: right;
  color: var(--accent);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  min-width: 32px;
}
.donut-legend:hover .dl-item:not(:hover) .dl-fill {
  opacity: 0.4;
}
/* 窄屏：insight row 单列 */
@media (max-width: 1100px) {
  .insights-row {
    grid-template-columns: 1fr;
  }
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
  position: relative;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--accent) 4%, transparent), transparent 40%),
    var(--glass-bg);
  backdrop-filter: blur(12px);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-lg);
  padding: 18px 20px;
  transition:
    border-color var(--motion) var(--easing),
    box-shadow var(--motion) var(--easing),
    transform var(--motion) var(--easing);
}
/* 卡片左上角 accent 光晕 + hover 时描边点亮上浮，两张 insight 卡观感统一为一套 HUD 面板。 */
.chart-card::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background: radial-gradient(480px 200px at 0% 0%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 68%);
  pointer-events: none;
  opacity: 1;
}
.chart-card:hover {
  border-color: color-mix(in srgb, var(--accent) 42%, transparent);
  box-shadow:
    0 0 0 1px color-mix(in srgb, var(--accent) 22%, transparent),
    0 14px 34px rgba(0, 0, 0, 0.32),
    0 0 26px color-mix(in srgb, var(--accent) 14%, transparent);
  transform: translateY(-2px);
}
.chart-card > * {
  position: relative;
}
.chart-head {
  margin-bottom: 16px;
}
/* 图例归位到卡片标题右侧：标题文本左、来源图例右，替代原来浮在图下方压曲线的居中图例。 */
.chart-head-legend {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px 18px;
  flex-wrap: wrap;
}
.chart-head-legend .chart-head-text {
  min-width: 0;
}
.chart-head-legend .chart-legend {
  margin-top: 0;
  justify-content: flex-end;
  padding-top: 2px;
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
