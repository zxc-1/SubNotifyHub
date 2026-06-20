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
          ticks: { font: { size: 11 }, color: 'rgba(127,127,127,0.7)' },
          grid: { color: 'rgba(127,127,127,0.12)' },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: { mode: 'index', intersect: false },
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
    <p v-if="!hasData" class="area-empty">暂无来源数据</p>
  </div>
</template>

<style scoped>
.area-chart {
  position: relative;
  width: 100%;
  height: 220px;
}
.area-chart canvas.is-empty {
  opacity: 0;
}
.area-empty {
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
