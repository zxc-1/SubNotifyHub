<script setup lang="ts">
// features/dedup/components/MonitorHistogram.vue —— 最近 24 小时入库重复分布（每小时一根柱）
// 只有「待确认」用 accent 发光，其余按处理程度分三档灰：已处理 > 仅通知 > 已忽略。
import { computed } from 'vue'
import type { MonitorLog } from '../api'
import { hourBuckets, type HourBucket } from '../monitorView'

const props = defineProps<{ logs: MonitorLog[]; total: number; partial?: boolean }>()

const BAR_PX = 44
const KINDS = [
  { key: 'pending', label: '待确认' },
  { key: 'handled', label: '已处理' },
  { key: 'notified', label: '仅通知' },
  { key: 'ignored', label: '已忽略' },
] as const

const buckets = computed(() => hourBuckets(props.logs))
const peak = computed(() => Math.max(1, ...buckets.value.map((b) => b.total)))
const sums = computed(() => {
  const s = { pending: 0, handled: 0, notified: 0, ignored: 0 }
  for (const b of buckets.value) for (const k of KINDS) s[k.key] += b[k.key]
  return s
})
const legend = computed(() => KINDS.filter((k) => sums.value[k.key] > 0))
const empty = computed(() => !buckets.value.some((b) => b.total))

const px = (n: number) => (n ? Math.max(3, Math.round((n / peak.value) * BAR_PX)) : 0)
function tip(b: HourBucket): string {
  const when = b.hoursAgo === 0 ? '最近 1 小时' : `${b.hoursAgo} 小时前`
  const parts = KINDS.filter((k) => b[k.key]).map((k) => `${k.label} ${b[k.key]}`)
  return `${when} · ${b.total} 条${parts.length ? `（${parts.join('、')}）` : ''}`
}
</script>

<template>
  <section class="mon-histo m-card" :aria-label="`最近 24 小时入库重复 ${total} 条，待确认 ${sums.pending} 条`">
    <div class="mh-bars" :class="{ 'is-empty': empty }">
      <div v-for="b in buckets" :key="b.hoursAgo" class="mh-bar" :title="tip(b)">
        <i v-if="b.pending" class="is-pending" :style="{ height: `${px(b.pending)}px` }" />
        <i v-if="b.handled" class="is-handled" :style="{ height: `${px(b.handled)}px` }" />
        <i v-if="b.notified" class="is-notified" :style="{ height: `${px(b.notified)}px` }" />
        <i v-if="b.ignored" class="is-ignored" :style="{ height: `${px(b.ignored)}px` }" />
      </div>
      <p v-if="empty" class="mh-empty">最近 24 小时没有入库重复</p>
    </div>
    <div class="mh-axis" aria-hidden="true"><span>24 小时前</span><span>12 小时前</span><span>现在</span></div>
    <div v-if="legend.length || partial" class="mh-legend">
      <span v-for="k in legend" :key="k.key"><i :class="`is-${k.key}`" />{{ k.label }}</span>
      <span v-if="partial" class="mh-partial">只统计了最近 {{ logs.length }} 条（共 {{ total }} 条）</span>
    </div>
  </section>
</template>

<style scoped>
.mon-histo {
  --mh-handled: rgba(255, 255, 255, 0.34);
  --mh-notified: rgba(255, 255, 255, 0.2);
  --mh-ignored: rgba(255, 255, 255, 0.1);
  padding: 16px 18px 12px;
}
:root[data-theme='light'] .mon-histo {
  --mh-handled: rgba(15, 23, 42, 0.32);
  --mh-notified: rgba(15, 23, 42, 0.18);
  --mh-ignored: rgba(15, 23, 42, 0.09);
}
.mh-bars {
  position: relative;
  display: grid;
  grid-template-columns: repeat(24, minmax(0, 1fr));
  gap: 6px;
  align-items: end;
  height: 52px;
}
/* 自下而上堆叠：第一个子元素（待确认）贴底 */
.mh-bar {
  display: flex;
  flex-direction: column-reverse;
  gap: 2px;
  height: 100%;
  overflow: hidden;
  border-bottom: 1px solid var(--m-line);
}
.mh-bar i {
  display: block;
  flex-shrink: 0;
  border-radius: 3px;
}
.mh-bars .is-pending,
.mh-legend .is-pending {
  background: var(--accent-2);
  box-shadow: 0 0 10px color-mix(in srgb, var(--accent-2) 50%, transparent);
}
.mh-bars .is-handled,
.mh-legend .is-handled {
  background: var(--mh-handled);
}
.mh-bars .is-notified,
.mh-legend .is-notified {
  background: var(--mh-notified);
}
.mh-bars .is-ignored,
.mh-legend .is-ignored {
  background: var(--mh-ignored);
}
.mh-bars.is-empty .mh-bar {
  opacity: 0.6;
}
.mh-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.mh-axis {
  display: flex;
  justify-content: space-between;
  margin-top: 6px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.mh-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-top: 8px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.mh-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.mh-legend i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
}
.mh-partial {
  margin-left: auto;
}
@media (max-width: 768px) {
  .mh-bars {
    gap: 3px;
  }
}
</style>
