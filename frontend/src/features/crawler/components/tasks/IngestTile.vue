<script setup lang="ts">
// features/crawler/components/tasks/IngestTile.vue —— 24 小时入库
// 数字取 range=day 的最新一桶（后端 daily 桶是滚动 24 小时窗口，不是自然日），涨跌对比前一桶；
// 底部是近 14 桶走势。前一桶为 0 时不给百分比（避免 ∞%）。

import { computed } from 'vue'
import BentoTile from './BentoTile.vue'
import type { DashDailyPoint } from '../../api'
import { sparkPoints } from '../../tasksViz'

const props = defineProps<{ daily: DashDailyPoint[] }>()

const uid = `it-${Math.random().toString(36).slice(2, 9)}`
const W = 300
const H = 70

const totals = computed(() => props.daily.map((d) => Math.max(0, Number(d.total) || 0)))
const current = computed(() => totals.value[totals.value.length - 1] ?? 0)
const previous = computed(() => totals.value[totals.value.length - 2] ?? 0)
const delta = computed(() => (previous.value > 0 ? Math.round(((current.value - previous.value) / previous.value) * 100) : null))

// 没有数据或全为 0：画一条虚线基线，不画贴底的发光线（像描边，读不出「没有入库」）
const empty = computed(() => !totals.value.some((v) => v > 0))
const path = computed(() => {
  const pts = sparkPoints(totals.value.slice(-14), W, H, { pad: 6, fromMin: true })
  if (!pts.length) return { line: '', area: '' }
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ')
  return { line, area: `${line} L${W} ${H} L0 ${H} Z` }
})
</script>

<template>
  <BentoTile variant="ingest" name="24 小时入库" en="INGESTED · 24H" icon="export" class="it-root" data-test="tile-ingest">
    <div class="it-big">
      <span class="it-num bt-num" data-test="ingest-total">{{ current.toLocaleString() }}</span>
      <span
        v-if="delta !== null"
        class="it-delta"
        :class="{ down: delta < 0 }"
        data-test="ingest-delta"
        title="较前 24 小时"
      >
        {{ delta >= 0 ? '↑' : '↓' }} {{ Math.abs(delta) }}%
      </span>
    </div>
    <div class="it-spark" aria-hidden="true">
      <svg :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none">
        <defs>
          <linearGradient :id="`${uid}-fill`" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stop-color="#2dd4bf" stop-opacity="0.32" />
            <stop offset="1" stop-color="#2dd4bf" stop-opacity="0" />
          </linearGradient>
        </defs>
        <line v-if="empty" x1="0" :x2="W" :y1="H - 8" :y2="H - 8" class="it-base" vector-effect="non-scaling-stroke" data-test="ingest-spark-empty" />
        <template v-else>
          <path :d="path.area" :fill="`url(#${uid}-fill)`" />
          <path :d="path.line" class="it-line" vector-effect="non-scaling-stroke" />
        </template>
      </svg>
    </div>
  </BentoTile>
</template>

<style scoped>
.it-big {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-top: 18px;
}
.it-num {
  font-size: 46px;
}
.it-delta {
  height: 22px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: #5eead4;
  background: rgba(45, 212, 191, 0.12);
}
/* 只有上涨用青色；下降保持中性（亮色主题下也一样） */
:root[data-theme='light'] .it-delta:not(.down) {
  color: #0f766e;
}
.it-delta.down {
  color: var(--muted);
  background: var(--surface-2);
}
.it-spark {
  flex: 1;
  min-height: 0;
  margin: 10px -22px -20px;
}
.it-spark svg {
  width: 100%;
  height: 100%;
  display: block;
}
.it-base {
  stroke: var(--border-strong);
  stroke-dasharray: 3 4;
}
.it-line {
  fill: none;
  stroke: #2dd4bf;
  stroke-width: 2;
  filter: drop-shadow(0 0 5px #2dd4bf);
}
@media (max-width: 767px) {
  .it-spark {
    min-height: 70px;
  }
}
</style>
