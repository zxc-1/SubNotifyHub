<script setup lang="ts">
// charts/TrendBar.vue —— 入库趋势柱状图（旧版视觉，#trendChart canvas）
// 数据：labels + values；视觉跟随 --accent / --accent-2 / --text-muted。

import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { Chart, BarController, BarElement, LinearScale, CategoryScale, Tooltip } from 'chart.js'

Chart.register(BarController, BarElement, LinearScale, CategoryScale, Tooltip)

interface Props {
  labels: string[]
  values: number[]
}

const props = defineProps<Props>()

const canvasRef = ref<HTMLCanvasElement | null>(null)
let chart: Chart<'bar'> | null = null

const hasData = computed(() => props.values.some((v) => v > 0))
const ariaSummary = computed(() => {
  if (!hasData.value) return '近期入库趋势：暂无数据'
  const peak = Math.max(...props.values)
  const total = props.values.reduce((a, b) => a + b, 0)
  return `近期入库趋势：共 ${total} 项，单日峰值 ${peak} 项`
})

function readCssVar(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

function buildGradient(ctx: CanvasRenderingContext2D): CanvasGradient {
  const grad = ctx.createLinearGradient(0, 0, 0, 220)
  grad.addColorStop(0, readCssVar('--accent', '#e85d04'))
  grad.addColorStop(1, readCssVar('--accent-2', '#ffba08'))
  return grad
}

function applyTheme(): void {
  if (!chart) return
  const ctx = chart.ctx
  const tickColor = readCssVar('--text-muted', '#9ca3af')
  const isLight = document.documentElement.getAttribute('data-theme') === 'light'
  const gridColor = isLight ? 'rgba(15, 23, 42, 0.08)' : 'rgba(255, 255, 255, 0.08)'

  chart.data.datasets[0].backgroundColor = buildGradient(ctx)
  const scales = chart.options.scales as Record<string, Record<string, unknown>>
  const xTicks = scales.x?.ticks as Record<string, unknown> | undefined
  const yTicks = scales.y?.ticks as Record<string, unknown> | undefined
  const yGrid = scales.y?.grid as Record<string, unknown> | undefined
  if (xTicks) xTicks.color = tickColor
  if (yTicks) yTicks.color = tickColor
  if (yGrid) yGrid.color = gridColor
  chart.update('none')
}

function ensureChart(): void {
  if (chart || !canvasRef.value) return
  const ctx = canvasRef.value.getContext('2d')
  if (!ctx) return
  chart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: props.labels,
      datasets: [
        {
          data: props.values,
          backgroundColor: buildGradient(ctx),
          borderRadius: 10,
          borderSkipped: false,
          barThickness: 26,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false }, tooltip: { mode: 'index', intersect: false } },
      scales: {
        x: { grid: { display: false }, ticks: { color: '#9ca3af', font: { size: 11 } } },
        y: {
          beginAtZero: true,
          grid: { color: 'rgba(255,255,255,.08)' },
          ticks: { color: '#9ca3af', font: { size: 11 } },
        },
      },
      animation: { duration: 600, easing: 'easeOutQuart' },
    },
  })
  applyTheme()
}

watch(
  () => [props.labels, props.values],
  () => {
    if (!chart) return
    chart.data.labels = props.labels
    chart.data.datasets[0].data = props.values
    chart.update()
  },
  { deep: true },
)

let themeObserver: MutationObserver | null = null

onMounted(() => {
  ensureChart()
  themeObserver = new MutationObserver(applyTheme)
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme', 'style'],
  })
})

onBeforeUnmount(() => {
  themeObserver?.disconnect()
  themeObserver = null
  chart?.destroy()
  chart = null
})
</script>

<template>
  <div class="chart-wrapper" role="img" :aria-label="ariaSummary">
    <canvas ref="canvasRef" id="trendChart" :class="{ 'is-empty': !hasData }" />
    <p v-if="!hasData" class="chart-empty">暂无入库数据</p>
  </div>
</template>

<style scoped>
/* 入库趋势柱状图 —— 从 dashboard.css charts 块迁入（scoped） */
.chart-wrapper {
  height: 180px;
  position: relative;
}
.chart-wrapper canvas {
  width: 100% !important;
  height: 100% !important;
}
.chart-wrapper canvas.is-empty {
  opacity: 0;
}
.chart-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: var(--fs-base);
  color: var(--text-muted);
  pointer-events: none;
}
</style>
