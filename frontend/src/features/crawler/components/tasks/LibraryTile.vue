<script setup lang="ts">
// features/crawler/components/tasks/LibraryTile.vue —— 板块库存 treemap
// 真实板块按量降序，最多 7 块；放不下时从尾部起聚合成「其余 N 个」并固定排最后（它不是一个板块，不该抢前排）。
// 块数按容器实测宽高决定：每块都要能横排写下名称（fitTreemapCount），宁可少放几块也不出现竖排细条；
// 没量到尺寸（jsdom / SSR）时按上限 7 块。布局用偏扁宽的 squarify 再换算成百分比定位；
// 来源切换从 meta.sources 派生（value 用 canonical）。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import BentoTile from './BentoTile.vue'
import CrawlerSeg from '../CrawlerSeg.vue'
import type { SectionStockItem, SourceMeta } from '../../api'
import { canonicalizeSource, SOURCE_IDS, sourceLabel } from '../../sourceMap'
import { SECTION_PALETTE, SECTION_REST_COLOR } from '../../tasksPalette'
import { fitTreemapCount, LABEL_ASPECT, squarify, treemapLabelMode } from '../../tasksViz'

const props = defineProps<{
  stock: SectionStockItem[]
  source: string
  sources: Array<Pick<SourceMeta, 'id' | 'label'>>
}>()
const emit = defineEmits<{ source: [value: string] }>()

const MAX_CELLS = 7
const REST_KEY = '__rest__'

// 实测容器尺寸（jsdom / SSR 下没有布局，回退到设计稿的 1.94:1，块数按上限）
const mapEl = ref<HTMLElement | null>(null)
const box = ref({ w: 194, h: 100 })
const measured = ref(false)
let ro: ResizeObserver | null = null
function measure(): void {
  const el = mapEl.value
  if (!el) return
  const { width, height } = el.getBoundingClientRect()
  if (width > 0 && height > 0) {
    box.value = { w: width, h: height }
    measured.value = true
  }
}
onMounted(() => {
  measure()
  if (typeof ResizeObserver === 'undefined' || !mapEl.value) return
  ro = new ResizeObserver(measure)
  ro.observe(mapEl.value)
})
onBeforeUnmount(() => ro?.disconnect())

const sorted = computed(() =>
  props.stock
    .map((s) => ({ name: String(s.name ?? '').trim() || '未分类', value: Math.max(0, Number(s.value) || 0) }))
    .filter((s) => s.value > 0)
    .sort((a, b) => b.value - a.value),
)
const total = computed(() => sorted.value.reduce((a, s) => a + s.value, 0))

interface Cell {
  key: string
  name: string
  value: number
  color: string
  members: string[]
}
const cellCount = computed(() => {
  const values = sorted.value.map((s) => s.value)
  if (!measured.value) return Math.min(MAX_CELLS, values.length)
  return fitTreemapCount(values, box.value.w, box.value.h, MAX_CELLS)
})
const cells = computed<Cell[]>(() => {
  const list = sorted.value
  const k = cellCount.value
  if (list.length <= k) {
    return list.map((s, i) => ({ key: s.name, name: s.name, value: s.value, color: SECTION_PALETTE[i % SECTION_PALETTE.length], members: [] }))
  }
  const head = list.slice(0, k - 1)
  const rest = list.slice(k - 1)
  return [
    ...head.map((s, i) => ({ key: s.name, name: s.name, value: s.value, color: SECTION_PALETTE[i], members: [] })),
    {
      key: REST_KEY,
      name: `其余 ${rest.length} 个`,
      value: rest.reduce((a, s) => a + s.value, 0),
      color: SECTION_REST_COLOR,
      members: rest.map((s) => s.name),
    },
  ]
})

function compact(v: number): string {
  return v >= 10_000 ? `${(v / 10_000).toFixed(1)} 万` : v.toLocaleString()
}
function cellTitle(c: Cell): string {
  const pct = total.value > 0 ? Math.round((c.value / total.value) * 1000) / 10 : 0
  const base = `${c.name} · ${c.value.toLocaleString()}（${pct}%）`
  if (!c.members.length) return base
  const more = c.members.length > 8 ? ' 等' : ''
  return `${base}：${c.members.slice(0, 8).join('、')}${more}`
}

const rects = computed(() => {
  const { w, h } = box.value
  const byKey = new Map(cells.value.map((c) => [c.key, c]))
  return squarify(
    cells.value.map((c) => ({ key: c.key, value: c.value })),
    w,
    h,
    LABEL_ASPECT,
  ).map((r) => {
    const c = byKey.get(r.key)!
    return {
      ...c,
      title: cellTitle(c),
      label: treemapLabelMode(r.w, r.h),
      style: {
        left: `calc(${(r.x / w) * 100}% + 2px)`,
        top: `calc(${(r.y / h) * 100}% + 2px)`,
        width: `calc(${(r.w / w) * 100}% - 4px)`,
        height: `calc(${(r.h / h) * 100}% - 4px)`,
        '--c': c.color,
      },
    }
  })
})

const sectionsLabel = computed(() => (sorted.value.length ? `${sorted.value.length} SECTIONS` : 'SECTIONS'))

// meta 还没加载时回退到已知 canonical 来源，保证切换可用
const sourceOptions = computed(() => {
  const ids: string[] = []
  const metaIds = props.sources.map((s) => canonicalizeSource(s.id)).filter(Boolean)
  for (const id of metaIds.length ? metaIds : [...SOURCE_IDS]) if (!ids.includes(id)) ids.push(id)
  return [{ value: 'all', label: '全部' }, ...ids.map((id) => ({ value: id, label: sourceLabel(id) }))]
})
const current = computed(() => canonicalizeSource(props.source) || 'all')
</script>

<template>
  <BentoTile variant="library" name="板块库存" :en="sectionsLabel" icon="layers" class="lb-root" data-test="tile-library">
    <template #tools>
      <span class="lb-total"><b class="bt-num" data-test="library-total">{{ total.toLocaleString() }}</b><span>条</span></span>
    </template>
    <div ref="mapEl" class="lb-map">
      <div v-if="rects.length" class="lb-cells" role="list" aria-label="各板块库存">
        <div
          v-for="c in rects"
          :key="c.key"
          class="lb-cell"
          :class="{ 'is-rest': c.key === REST_KEY }"
          :style="c.style"
          :title="c.title"
          :aria-label="c.title"
          :data-name="c.name"
          role="listitem"
          data-test="library-cell"
        >
          <template v-if="c.label !== 'none'">
            <b>{{ c.name }}</b>
            <span v-if="c.label === 'full'">{{ compact(c.value) }}</span>
          </template>
        </div>
      </div>
      <div v-else class="lb-empty">暂无库存数据</div>
    </div>
    <CrawlerSeg
      class="lb-src"
      size="sm"
      label="库存来源"
      :model-value="current"
      :options="sourceOptions"
      data-test="db-source-switch"
      @update:model-value="emit('source', $event)"
    />
  </BentoTile>
</template>

<style scoped>
.lb-total {
  display: flex;
  align-items: baseline;
  gap: 6px;
  white-space: nowrap;
}
.lb-total b {
  font-size: 20px;
}
.lb-total span {
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.lb-map {
  position: relative;
  flex: 1;
  min-height: 0;
  margin: 12px -2px 0;
}
.lb-cells {
  position: absolute;
  inset: 0;
}
.lb-cell {
  position: absolute;
  overflow: hidden;
  padding: 7px;
  border-radius: 9px;
  color: #fff;
  background: linear-gradient(145deg, var(--c), color-mix(in srgb, var(--c) 55%, #0d0e12));
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.25),
    inset 0 0 0 1px rgba(255, 255, 255, 0.06);
  transition: filter var(--motion-fast) var(--easing);
}
.lb-cell:hover {
  filter: brightness(1.12);
}
.lb-cell b {
  display: block;
  font-size: var(--fs-xs);
  line-height: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
}
.lb-cell span {
  display: block;
  font-size: 10px;
  line-height: 13px;
  opacity: 0.85;
  white-space: nowrap;
}
.lb-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  border: 1px dashed var(--border);
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.lb-src {
  display: flex;
  margin-top: 12px;
}
.lb-src.seg :deep(button) {
  flex: 1;
  min-width: 0;
  padding: 0 6px;
}
@media (max-width: 767px) {
  .lb-map {
    min-height: 170px;
  }
}
</style>
