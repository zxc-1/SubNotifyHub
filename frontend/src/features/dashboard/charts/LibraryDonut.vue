<script setup lang="ts">
// charts/LibraryDonut.vue —— 本周入库分布饼图（旧版 .pie-chart-wrap + #libraryChart）

import { ref, onMounted, onBeforeUnmount, watch, computed } from 'vue'
import { Chart, DoughnutController, ArcElement, Tooltip } from 'chart.js'
import type { WeeklyBreakdown } from '../api'

Chart.register(DoughnutController, ArcElement, Tooltip)

interface Props {
  data: WeeklyBreakdown | null | undefined
  size?: number
}

const props = withDefaults(defineProps<Props>(), { size: 160 })

const canvasRef = ref<HTMLCanvasElement | null>(null)
let chart: Chart<'doughnut'> | null = null

const COLORS_ACTIVE = ['#e85d04', '#3b82f6', '#22c55e'] as const
const COLORS_EMPTY = ['#4b5563', '#6b7280', '#9ca3af'] as const

const values = computed<[number, number, number]>(() => {
  const d = props.data
  if (!d) return [0, 0, 0]
  return [d.movie, d.series, d.other]
})

const hasData = computed(() => values.value.some((v) => v > 0))
const displayValues = computed(() => (hasData.value ? values.value : [1, 1, 1]))

function colors(): readonly string[] {
  return hasData.value ? COLORS_ACTIVE : COLORS_EMPTY
}

function ensureChart(): void {
  if (chart || !canvasRef.value) return
  const ctx = canvasRef.value.getContext('2d')
  if (!ctx) return
  chart = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: ['电影', '剧集', '其他'],
      datasets: [
        {
          data: [...displayValues.value],
          backgroundColor: [...colors()],
          borderWidth: 0,
          hoverOffset: 4,
        },
      ],
    },
    options: {
      responsive: false,
      cutout: '62%',
      plugins: { legend: { display: false }, tooltip: { enabled: hasData.value } },
    },
  })
}

function updateChart(): void {
  if (!chart) return
  chart.data.datasets[0].data = [...displayValues.value]
  chart.data.datasets[0].backgroundColor = [...colors()]
  if (chart.options.plugins?.tooltip) {
    chart.options.plugins.tooltip.enabled = hasData.value
  }
  chart.update()
}

watch(() => props.data, updateChart, { deep: true })

onMounted(ensureChart)
onBeforeUnmount(() => {
  chart?.destroy()
  chart = null
})
</script>

<template>
  <div class="pie-chart-wrap">
    <canvas ref="canvasRef" id="libraryChart" :width="size" :height="size" />
    <div class="pie-legend">
      <div class="legend-item">
        <span class="legend-dot" style="background: #e85d04" />电影 <b>{{ values[0] }}</b>
      </div>
      <div class="legend-item">
        <span class="legend-dot" style="background: #3b82f6" />剧集 <b>{{ values[1] }}</b>
      </div>
      <div class="legend-item">
        <span class="legend-dot" style="background: #22c55e" />其他 <b>{{ values[2] }}</b>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 本周入库分布饼图 —— 从 dashboard.css charts 块迁入（scoped）。
 * ≤768px 列布局 responsive 已一并迁入本块（原 dashboard.css 共享 @media）。 */
.pie-chart-wrap {
  display: flex;
  align-items: center;
  gap: 20px;
}
.pie-chart-wrap canvas {
  flex: 0 0 auto;
  max-width: 160px;
}
.pie-legend {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.legend-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.legend-item b {
  margin-left: auto;
  font-weight: 700;
}
.legend-dot {
  width: 10px;
  height: 10px;
  flex: 0 0 auto;
  border-radius: 50%;
}
@media (max-width: 768px) {
  .pie-chart-wrap {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
