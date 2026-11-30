<script setup lang="ts">
// features/crawler/components/tasks/VolumeTile.vue —— 抓取量：胶囊柱（屏幕使用时间式）
// 每桶一根，按来源分段堆叠；最新一桶点亮，其余压暗；虚线为区间均值。
// 后端 daily 桶是滚动窗口（day=14×1 天、week=8×7 天、month=6×30 天），档位文案与之对齐。
// 一次性回填巨峰按 robustCap 封顶：柱顶到轴，提示里保留真实值。
// 横轴日期按柱区实测宽度隔几根标一个（约 36px 一个标签），最新一桶必标；没量到宽度时 8 根以内全标、再多隔一根。

import { computed, ref, watch } from 'vue'
import BentoTile from './BentoTile.vue'
import CrawlerSeg from '../CrawlerSeg.vue'
import type { DashDailyPoint, DashRange } from '../../api'
import { sourceLabel } from '../../sourceMap'
import { sourceColor } from '../../tasksPalette'
import { bucketDateLabel, niceMax, robustCap } from '../../tasksViz'

const props = defineProps<{
  daily: DashDailyPoint[]
  range: DashRange
}>()
const emit = defineEmits<{ range: [value: DashRange] }>()

const RANGE_OPTIONS: ReadonlyArray<{ value: DashRange; label: string }> = [
  { value: 'day', label: '14 天' },
  { value: 'week', label: '8 周' },
  { value: 'month', label: '6 个月' },
]
const RANGE_META: Record<DashRange, { en: string; now: string; avg: string; span: string }> = {
  day: { en: 'VOLUME · 14 DAYS', now: '今天', avg: '日均', span: '近 14 天每天' },
  week: { en: 'VOLUME · 8 WEEKS', now: '本周', avg: '周均', span: '近 8 周每周' },
  month: { en: 'VOLUME · 6 MONTHS', now: '本月', avg: '月均', span: '近 6 个月每月' },
}
const meta = computed(() => RANGE_META[props.range] ?? RANGE_META.day)

// 柱区实测宽度：有数据才渲染柱区，所以跟着元素挂上 / 卸下重新观察
const colsEl = ref<HTMLElement | null>(null)
const colsWidth = ref(0)
function measure(): void {
  const width = colsEl.value?.getBoundingClientRect().width ?? 0
  if (width > 0) colsWidth.value = width
}
watch(
  colsEl,
  (el, _old, onCleanup) => {
    if (!el) return
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    onCleanup(() => ro.disconnect())
  },
  { flush: 'post' },
)
const LABEL_MIN_PX = 36

// 堆叠顺序：SHT 在最底，其次 X1080X、T66Y；未知来源按字母排在最上
const SOURCE_ORDER = ['sht', 'sehuatang', 'x1080x', 't66y']
function rank(key: string): number {
  const i = SOURCE_ORDER.indexOf(key.toLowerCase())
  return i < 0 ? SOURCE_ORDER.length : i
}
const sortKeys = (a: string, b: string): number => rank(a) - rank(b) || a.localeCompare(b)

const points = computed(() =>
  props.daily.map((d) => {
    const parts = Object.entries(d.by_source ?? {})
      .map(([key, v]) => ({ key, value: Math.max(0, Number(v) || 0) }))
      .filter((p) => p.value > 0)
      .sort((a, b) => sortKeys(a.key, b.key))
    const sum = parts.reduce((a, p) => a + p.value, 0)
    const total = Math.max(sum, Number(d.total) || 0)
    // 只有 total 没有来源拆分时，整根算一段中性色
    if (!parts.length && total > 0) parts.push({ key: 'all', value: total })
    return { date: d.date, total, parts }
  }),
)
const hasData = computed(() => points.value.some((p) => p.total > 0))
const legend = computed(() => {
  const keys = new Set<string>()
  for (const p of points.value) for (const s of p.parts) if (s.key !== 'all') keys.add(s.key)
  return [...keys].sort(sortKeys).map((key) => ({ key, label: sourceLabel(key), color: sourceColor(key) }))
})

const totals = computed(() => points.value.map((p) => p.total))
const axisMax = computed(() => niceMax(robustCap(totals.value) ?? Math.max(0, ...totals.value)))
const avg = computed(() => (totals.value.length ? Math.round(totals.value.reduce((a, v) => a + v, 0) / totals.value.length) : 0))

function pct(v: number): string {
  return `${Math.round((v / axisMax.value) * 1000) / 10}%`
}
function axisText(v: number): string {
  if (v >= 10_000) return `${Math.round(v / 1000) / 10}万`
  return v >= 10 ? String(Math.round(v)) : String(Math.round(v * 10) / 10)
}

const labelStride = computed(() => {
  const n = points.value.length
  if (colsWidth.value <= 0) return n <= 8 ? 1 : 2
  return Math.max(1, Math.ceil(LABEL_MIN_PX / (colsWidth.value / Math.max(1, n))))
})

const columns = computed(() => {
  const last = points.value.length - 1
  return points.value.map((p, i) => {
    const isNow = i === last
    const capped = p.total > axisMax.value
    // 封顶柱按比例缩到轴高，各段相对比例不变
    const scale = capped ? axisMax.value / p.total : 1
    const label = isNow ? meta.value.now : bucketDateLabel(p.date)
    const detail = p.parts.length > 1 ? `（${p.parts.map((s) => `${sourceLabel(s.key) || '全部'} ${s.value.toLocaleString()}`).join(' / ')}）` : ''
    return {
      key: `${p.date}-${i}`,
      isNow,
      capped,
      label,
      showLabel: isNow || (last - i) % labelStride.value === 0,
      title: `${label || '—'} · ${p.total.toLocaleString()} 条${detail}${capped ? ' · 超出坐标轴' : ''}`,
      // DOM 顺序自上而下：排序靠后的来源在上
      segs: [...p.parts].reverse().map((s) => ({
        key: s.key,
        style: { height: pct(s.value * scale), '--c': s.key === 'all' ? '#94a3b8' : sourceColor(s.key) },
      })),
    }
  })
})

// 均值被封顶的巨峰拉到坐标轴之外时不画线（数值仍在 aria-label 里）
const avgLine = computed(() => {
  if (avg.value <= 0 || avg.value > axisMax.value) return null
  return { ratio: avg.value / axisMax.value, text: `${meta.value.avg} ${axisText(avg.value)}` }
})
const grid = computed(() =>
  [0, 0.5, 1].map((r) => ({
    key: r,
    top: `${(1 - r) * 100}%`,
    text: axisText(axisMax.value * r),
    // 刻度字和均值字离得太近时让位给均值
    hideText: avgLine.value != null && Math.abs(r - avgLine.value.ratio) < 0.09,
  })),
)
const ariaLabel = computed(() => {
  const latest = points.value[points.value.length - 1]
  return `${meta.value.span}抓取量，${meta.value.avg} ${avg.value} 条，${meta.value.now} ${latest?.total ?? 0} 条`
})
</script>

<template>
  <BentoTile variant="volume" name="抓取量" :en="meta.en" icon="bars" class="vt-root" data-test="tile-volume">
    <template #tools>
      <div v-if="legend.length" class="vt-legend" data-test="volume-legend">
        <span v-for="l in legend" :key="l.key"><i :style="{ background: l.color, color: l.color }"></i>{{ l.label }}</span>
      </div>
      <CrawlerSeg
        class="vt-range"
        size="sm"
        label="抓取量时间范围"
        :model-value="range"
        :options="RANGE_OPTIONS"
        data-test="volume-range"
        @update:model-value="emit('range', $event as DashRange)"
      />
    </template>

    <div v-if="hasData" class="vt-chart" role="img" :aria-label="ariaLabel">
      <div class="vt-grid" aria-hidden="true">
        <span v-for="g in grid" :key="g.key" class="vt-gridline" :style="{ top: g.top }"><em v-if="!g.hideText">{{ g.text }}</em></span>
        <span v-if="avgLine" class="vt-avg" :style="{ top: `${(1 - avgLine.ratio) * 100}%` }"><em data-test="volume-avg">{{ avgLine.text }}</em></span>
      </div>
      <div ref="colsEl" class="vt-cols" :style="{ '--n': columns.length }">
        <div
          v-for="c in columns"
          :key="c.key"
          class="vt-col"
          :class="{ now: c.isNow, capped: c.capped }"
          :title="c.title"
          data-test="volume-col"
        >
          <i v-for="s in c.segs" :key="s.key" class="vt-seg" :style="s.style" :data-src="s.key"></i>
          <span v-if="c.showLabel" class="vt-x">{{ c.label }}</span>
        </div>
      </div>
    </div>
    <div v-else class="vt-empty">暂无抓取数据</div>
  </BentoTile>
</template>

<style scoped>
.vt-legend {
  display: flex;
  gap: 14px;
  font-size: var(--fs-sm);
  color: var(--muted);
  white-space: nowrap;
}
.vt-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.vt-range {
  margin-left: auto;
}
.vt-legend i {
  width: 8px;
  height: 8px;
  border-radius: 3px;
  box-shadow: 0 0 8px currentColor;
}
.vt-chart {
  position: relative;
  flex: 1;
  min-height: 0;
  margin-top: 14px;
}
.vt-grid,
.vt-cols {
  position: absolute;
  inset: 0 48px 20px 0;
}
.vt-gridline,
.vt-avg {
  position: absolute;
  left: 0;
  right: 0;
  border-top: 1px dashed var(--divider);
}
.vt-gridline em,
.vt-avg em {
  position: absolute;
  left: calc(100% + 8px);
  top: -7px;
  font-style: normal;
  font-size: 10px;
  white-space: nowrap;
  color: var(--text-faint);
}
.vt-avg {
  border-top-color: color-mix(in srgb, var(--accent-2) 60%, transparent);
}
.vt-avg em {
  top: -8px;
  font-weight: 600;
  color: var(--accent-2);
}
.vt-cols {
  display: flex;
  align-items: flex-end;
  justify-content: space-around;
  gap: 4px;
}
/* 柱宽取槽宽的一半，封顶 56px：14 桶细一些，6 桶粗一些 */
.vt-col {
  position: relative;
  flex: 0 1 min(56px, calc(50% / var(--n, 14)));
  min-width: 10px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  opacity: 0.72;
  transition: opacity var(--motion-fast) var(--easing);
}
.vt-col:hover,
.vt-col.now {
  opacity: 1;
}
/* 段间 3px 缝用透明上边框做（border-box 内），柱高百分比保持精确 */
.vt-seg {
  display: block;
  width: 100%;
  min-height: 4px;
  border-radius: 7px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--c) 45%, #fff), var(--c) 70%) padding-box;
}
.vt-seg + .vt-seg {
  border-top: 3px solid transparent;
  min-height: 7px;
}
.vt-col.now .vt-seg {
  box-shadow: 0 0 16px -2px var(--c);
}
.vt-col.capped::before {
  content: '';
  position: absolute;
  top: -6px;
  left: 15%;
  right: 15%;
  border-top: 2px dashed var(--text-faint);
}
.vt-x {
  position: absolute;
  top: calc(100% + 6px);
  left: 50%;
  transform: translateX(-50%);
  font-size: 10px;
  white-space: nowrap;
  color: var(--text-faint);
}
.vt-col.now .vt-x {
  font-weight: 600;
  color: var(--text);
}
.vt-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 14px;
  border-radius: 14px;
  border: 1px dashed var(--border);
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
@media (max-width: 767px) {
  .vt-root :deep(.bt-head) {
    flex-wrap: wrap;
    row-gap: 12px;
  }
  /* 窄屏图例和档位一行放不下时档位换到下一行（靠右），不被挤出卡片 */
  .vt-root :deep(.bt-tools) {
    margin-left: 0;
    width: 100%;
    flex-wrap: wrap;
    row-gap: 10px;
  }
  .vt-legend {
    gap: 10px;
  }
  .vt-chart {
    min-height: 180px;
  }
}
</style>
