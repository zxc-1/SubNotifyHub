<script setup lang="ts">
// features/dedup/charts/EventStripe.vue —— 事件时间窗热力条（SVG 版）
// 输入：events 时间戳数组 + range；按 range 分桶，命中越多颜色越深。

import { computed } from 'vue'

interface Props {
  events: Array<number | string | null | undefined>
  range?: '24h' | '7d' | '30d'
  height?: number
}

const props = withDefaults(defineProps<Props>(), { range: '24h', height: 36 })

const RANGE_BUCKETS = {
  '24h': { spanMs: 24 * 3600 * 1000, bins: 144, binMs: 600 * 1000 },
  '7d': { spanMs: 7 * 24 * 3600 * 1000, bins: 168, binMs: 3600 * 1000 },
  '30d': { spanMs: 30 * 24 * 3600 * 1000, bins: 120, binMs: 6 * 3600 * 1000 },
} as const

function normTs(t: number | string | null | undefined): number {
  if (t == null) return 0
  const n = typeof t === 'string' ? Date.parse(t) : Number(t)
  if (!Number.isFinite(n) || n <= 0) return 0
  return n < 1e12 ? n * 1000 : n
}

const bins = computed(() => {
  const cfg = RANGE_BUCKETS[props.range] ?? RANGE_BUCKETS['24h']
  const now = Date.now()
  const start = now - cfg.spanMs
  const arr = new Array<number>(cfg.bins).fill(0)
  for (const e of props.events) {
    const t = normTs(e)
    if (t < start || t > now) continue
    const idx = Math.floor((t - start) / cfg.binMs)
    if (idx >= 0 && idx < cfg.bins) arr[idx]++
  }
  return arr
})

const maxV = computed(() => bins.value.reduce((a, b) => Math.max(a, b), 0))
const total = computed(() => bins.value.reduce((a, b) => a + b, 0))
const rangeLabel = computed(() =>
  props.range === '7d' ? '近 7 天' : props.range === '30d' ? '近 30 天' : '近 24 小时',
)

function pad(n: number): string {
  return n < 10 ? `0${n}` : `${n}`
}
function fmtBucket(idx: number): string {
  const cfg = RANGE_BUCKETS[props.range] ?? RANGE_BUCKETS['24h']
  const now = Date.now()
  const start = now - cfg.spanMs + idx * cfg.binMs
  const end = start + cfg.binMs
  const sd = new Date(start)
  const ed = new Date(end)
  if (props.range === '24h') {
    return `${pad(sd.getHours())}:${pad(sd.getMinutes())}–${pad(ed.getHours())}:${pad(ed.getMinutes())}`
  }
  return `${pad(sd.getMonth() + 1)}-${pad(sd.getDate())} ${pad(sd.getHours())}时 → ${pad(ed.getMonth() + 1)}-${pad(ed.getDate())} ${pad(ed.getHours())}时`
}
</script>

<template>
  <div class="stripe" :style="{ height: height + 'px' }">
    <svg
      class="canvas"
      :viewBox="`0 0 ${bins.length} 10`"
      preserveAspectRatio="none"
      role="img"
      :aria-label="`${rangeLabel}共 ${total} 次入库`"
    >
      <template v-if="maxV === 0">
        <rect x="0" y="4" :width="bins.length" height="2" fill="rgba(127,127,127,0.18)" />
      </template>
      <template v-else>
        <rect
          v-for="(v, i) in bins"
          :key="i"
          :x="i + 0.1"
          :y="10 - Math.max(0.6, (v / maxV) * 10)"
          :width="0.8"
          :height="Math.max(0.6, (v / maxV) * 10)"
          :fill="v === 0 ? 'rgba(127,127,127,0.16)' : 'var(--accent)'"
          :opacity="v === 0 ? 1 : 0.4 + 0.6 * (v / maxV)"
        >
          <title>{{ fmtBucket(i) }} · {{ v }} 次</title>
        </rect>
      </template>
    </svg>
    <span v-if="maxV === 0" class="hint">{{ rangeLabel }}内无事件</span>
    <span v-else class="legend">总 {{ total }} · 单段最多 {{ maxV }}</span>
  </div>
</template>

<style scoped>
.stripe {
  position: relative;
  width: 100%;
  background: var(--surface-2, var(--surface-1));
  border-radius: var(--radius-sm, 8px);
  overflow: hidden;
}
.canvas {
  width: 100%;
  height: 100%;
  display: block;
}
.hint,
.legend {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: var(--fs-xs);
  color: var(--text-muted);
  pointer-events: none;
}
.legend {
  justify-content: flex-end;
  padding-right: 8px;
  color: color-mix(in srgb, var(--accent) 80%, var(--text-muted));
}
</style>
