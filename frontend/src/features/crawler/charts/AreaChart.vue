<script setup lang="ts">
// features/crawler/charts/AreaChart.vue —— 堆叠面积图（每来源 / 每日）
// 使用 Chart.js line + fill:'origin'

import {
  Chart,
  LineController,
  LineElement,
  PointElement,
  Filler,
  LinearScale,
  CategoryScale,
  Tooltip,
  type ChartConfiguration,
} from 'chart.js'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { DashDailyPoint, DashRange } from '../api'

Chart.register(LineController, LineElement, PointElement, Filler, LinearScale, CategoryScale, Tooltip)

interface Props {
  daily: DashDailyPoint[]
  range?: DashRange
}
const props = withDefaults(defineProps<Props>(), { range: 'day' })

const SERIES: Array<{ key: string; color: string; label: string }> = [
  { key: 'sht', color: '#ff6b35', label: 'sehuatang' },
  { key: 't66y', color: '#ffba08', label: 't66y' },
  { key: 'x1080x', color: '#a855f7', label: 'x1080x' },
]

const canvasRef = ref<HTMLCanvasElement | null>(null)
let chart: Chart | null = null

const hasData = computed(() =>
  props.daily.some((p) => SERIES.some((s) => ((p.by_source?.[s.key] as number) ?? 0) > 0)),
)
const ariaSummary = computed(() => {
  if (!hasData.value) return '来源贡献趋势：暂无数据'
  const total = props.daily.reduce(
    (sum, p) => sum + SERIES.reduce((s2, s) => s2 + (((p.by_source?.[s.key] as number) ?? 0)), 0),
    0,
  )
  return `来源贡献趋势：${props.daily.length} 个时间点，共 ${total} 项`
})

function labelFor(p: DashDailyPoint): string {
  return p.date.slice(5) || p.date
}

// 每桶堆叠总量（sht+t66y+x1080x），供稳健 y 轴上限计算。
function stackedTotals(): number[] {
  return props.daily.map((p) =>
    SERIES.reduce((sum, s) => sum + ((p.by_source?.[s.key] as number | undefined) ?? 0), 0),
  )
}

// 稳健 y 轴上限：取堆叠总量的 p92 分位（含 10% headroom），裁掉一次性回填/批量入库的
// 离群巨峰，让其余日常抓取量铺开可读。仅当分位上限显著低于真实峰值（存在离群）时才封顶，
// 否则返回 undefined 交给 Chart.js 自动铺满——数据平稳时不做任何裁剪。
function robustYMax(): number | undefined {
  const totals = stackedTotals().filter((v) => v > 0)
  if (totals.length < 4) return undefined
  const sorted = totals.slice().sort((a, b) => a - b)
  const peak = sorted[sorted.length - 1]
  const p92 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.92))]
  // 峰值未显著超出 p92（<1.5x）说明分布平稳，无需封顶。
  if (peak < p92 * 1.5) return undefined
  const capped = Math.ceil((p92 * 1.1) / 10) * 10
  return capped > 0 ? capped : undefined
}

function build(): ChartConfiguration<'line'> {
  const labels = props.daily.map(labelFor)
  const datasets = SERIES.map((s) => ({
    label: s.label,
    data: props.daily.map((p) => (p.by_source?.[s.key] as number | undefined) ?? 0),
    backgroundColor: s.color + '44',
    borderColor: s.color,
    borderWidth: 1.6,
    fill: 'origin',
    tension: 0.3,
    pointRadius: 0,
    pointHoverRadius: 3,
  }))
  const yMax = robustYMax()
  return {
    type: 'line',
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: {
          stacked: true,
          ticks: { font: { size: 11 }, color: 'rgba(127,127,127,0.7)' },
          grid: { display: false },
        },
        y: {
          stacked: true,
          beginAtZero: true,
          // 封顶时超出的回填峰会被裁到顶（视觉可接受：趋势卡看的是日常节奏而非回填量）。
          max: yMax,
          ticks: { font: { size: 11 }, color: 'rgba(127,127,127,0.7)' },
          grid: { color: 'rgba(127,127,127,0.12)' },
        },
      },
      plugins: {
        legend: { display: false },
        // 暗色玻璃 tooltip：与页面玻璃态统一，替换 Chart.js 默认浅色气泡。
        tooltip: {
          mode: 'index',
          intersect: false,
          backgroundColor: 'rgba(17, 20, 28, 0.92)',
          borderColor: 'rgba(255, 255, 255, 0.12)',
          borderWidth: 1,
          cornerRadius: 8,
          padding: 10,
          titleColor: 'rgba(255, 255, 255, 0.92)',
          titleFont: { size: 12, weight: 'bold' },
          bodyColor: 'rgba(255, 255, 255, 0.78)',
          bodyFont: { size: 12 },
          bodySpacing: 4,
          boxPadding: 4,
          usePointStyle: true,
        },
      },
      interaction: { mode: 'index', intersect: false },
    },
  }
}

function render(): void {
  if (!canvasRef.value) return
  chart?.destroy()
  chart = new Chart(canvasRef.value, build())
}

watch(() => [props.daily, props.range], render, { deep: true })

onMounted(() => render())
onBeforeUnmount(() => {
  chart?.destroy()
  chart = null
})
</script>

<template>
  <div class="area-chart" role="img" :aria-label="ariaSummary">
    <canvas ref="canvasRef" :class="{ 'is-empty': !hasData }" />
    <div v-if="!hasData" class="area-empty">
      <!-- 空数据时用淡基线网格占位，避免透出背景海报墙显空 -->
      <div class="area-empty-grid" aria-hidden="true">
        <span></span><span></span><span></span><span></span>
      </div>
      <p class="area-empty-text">暂无来源数据</p>
    </div>
  </div>
</template>

<style scoped>
.area-chart {
  position: relative;
  flex: 1;
  min-width: 0;
  width: 100%;
  /* 填满外层 #areaChart（flex 撑满卡片剩余高度）；min-height 保底避免被压扁。
     maintainAspectRatio:false 需要容器有确定高度，故 100% + min-height 双保险。 */
  height: 100%;
  min-height: 260px;
}
.area-chart canvas.is-empty {
  opacity: 0;
}
.area-empty {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  pointer-events: none;
}
/* 淡基线占位网格：4 条渐隐柱，替代透出的背景海报，空态也显得"有内容" */
.area-empty-grid {
  display: flex;
  align-items: flex-end;
  gap: 10%;
  width: 60%;
  height: 45%;
  opacity: 0.5;
}
.area-empty-grid span {
  flex: 1;
  border-radius: 4px 4px 0 0;
  background: linear-gradient(180deg, var(--surface-3), transparent);
}
.area-empty-grid span:nth-child(1) {
  height: 40%;
}
.area-empty-grid span:nth-child(2) {
  height: 70%;
}
.area-empty-grid span:nth-child(3) {
  height: 30%;
}
.area-empty-grid span:nth-child(4) {
  height: 55%;
}
.area-empty-text {
  font-size: var(--fs-base);
  color: var(--text-muted);
  margin: 0;
}
</style>
