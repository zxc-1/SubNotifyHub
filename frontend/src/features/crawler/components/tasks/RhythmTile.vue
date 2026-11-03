<script setup lang="ts">
// features/crawler/components/tasks/RhythmTile.vue —— 入库节律：24 小时径向钟
// 数据是 task-dash?range=day 的 rhythm：滚动 24 小时、按小时分桶（按入库时间的小时数，
// 跟浏览器时区可能有偏差）。当前小时点亮，中心给高峰时段。

import { computed } from 'vue'
import BentoTile from './BentoTile.vue'
import { clockBars } from '../../tasksViz'

const props = defineProps<{
  rhythm: number[]
  nowHour: number
}>()

const S = 148
const CX = S / 2
const R0 = 34
const RMAX = 62

const bars = computed(() => clockBars(props.rhythm, { cx: CX, r0: R0, rMax: RMAX, minLen: 6 }))
const hasData = computed(() => bars.value.some((b) => b.value > 0))
const peak = computed(() => {
  if (!hasData.value) return '—'
  const top = bars.value.reduce((a, b) => (b.value > a.value ? b : a))
  return `${String(top.hour).padStart(2, '0')}:00`
})
const LABELS = [0, 6, 12, 18].map((h) => {
  const a = (h / 24) * Math.PI * 2 - Math.PI / 2
  return { h, x: CX + (RMAX + 9) * Math.cos(a), y: CX + (RMAX + 9) * Math.sin(a) + 3 }
})

function barColor(ratio: number, now: boolean): string {
  if (now) return '#fde68a'
  return `hsl(${28 + ratio * 14}, 95%, ${48 + ratio * 14}%)`
}
</script>

<template>
  <BentoTile variant="rhythm" name="入库节律" en="BY HOUR · 24H" icon="clock" class="rt-root" data-test="tile-rhythm">
    <div class="rt-clock">
      <svg :viewBox="`0 0 ${S} ${S}`" role="img" :aria-label="hasData ? `近 24 小时入库高峰 ${peak}` : '近 24 小时暂无入库'">
        <circle :cx="CX" :cy="CX" :r="R0 - 8" class="rt-face" />
        <line
          v-for="b in bars"
          :key="b.hour"
          :x1="b.x1.toFixed(1)"
          :y1="b.y1.toFixed(1)"
          :x2="b.x2.toFixed(1)"
          :y2="b.y2.toFixed(1)"
          class="rt-bar"
          :class="{ now: b.hour === nowHour }"
          :stroke="barColor(b.ratio, b.hour === nowHour)"
          :opacity="b.hour === nowHour ? 1 : 0.4 + b.ratio * 0.6"
          :data-hour="b.hour"
          data-test="rhythm-bar"
        >
          <title>{{ String(b.hour).padStart(2, '0') }}:00 · {{ b.value }} 条</title>
        </line>
        <text v-for="l in LABELS" :key="l.h" :x="l.x" :y="l.y" text-anchor="middle" class="rt-hr">{{ l.h }}</text>
      </svg>
      <div class="rt-c">
        <span class="rt-peak bt-num" data-test="rhythm-peak">{{ peak }}</span>
        <span class="rt-cap">{{ hasData ? '高峰时段' : '暂无数据' }}</span>
      </div>
    </div>
  </BentoTile>
</template>

<style scoped>
.rt-root {
  align-items: center;
}
.rt-root :deep(.bt-head) {
  align-self: stretch;
}
.rt-clock {
  position: relative;
  width: 148px;
  height: 148px;
  margin: auto 0;
}
.rt-clock svg {
  width: 100%;
  height: 100%;
  overflow: visible;
}
.rt-face {
  fill: none;
  stroke: var(--divider);
}
.rt-bar {
  stroke-width: 4.5;
  stroke-linecap: round;
}
.rt-bar.now {
  filter: drop-shadow(0 0 6px #fbbf24);
}
.rt-hr {
  font-size: 9px;
  fill: var(--text-faint);
}
.rt-c {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}
.rt-peak {
  font-size: 19px;
}
.rt-cap {
  margin-top: 4px;
  font-size: 10px;
  color: var(--text-faint);
}
</style>
