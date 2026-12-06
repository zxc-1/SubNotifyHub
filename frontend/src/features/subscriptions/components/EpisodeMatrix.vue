<script setup lang="ts">
// features/subscriptions/components/EpisodeMatrix.vue —— 剧集订阅的季 × 集矩阵（设计 6.2）
// 一格一集，颜色按状态；点一格在下面看这一集的记录（网盘文件 ID、STRM 产物、核验时间或预计播出）。
// 后端的季集记录里没有文件名、大小和质量（只有 file_id），这里就只写这些。手机上每季一行横向滚动。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { CatalogSeasonSummary, SubscriptionItemView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { buildMatrix, matrixCounts, otherSeasons, type MatrixCell } from '../episodeMatrix'

type SelectionLike = Parameters<typeof buildMatrix>[1]

const props = withDefaults(
  defineProps<{
    items: SubscriptionItemView[]
    selection: SelectionLike
    seasons?: CatalogSeasonSummary[]
  }>(),
  { seasons: () => [] },
)

const rows = computed(() => buildMatrix(props.items, props.selection, props.seasons))
const counts = computed(() => matrixCounts(rows.value))
const others = computed(() => otherSeasons(rows.value, props.seasons))
const picked = ref<{ season: number; episode: number } | null>(null)
const pickedCell = computed<MatrixCell | null>(() => {
  const at = picked.value
  if (!at) return null
  const row = rows.value.find((r) => r.season === at.season)
  return row?.cells.find((c) => c.episode === at.episode) ?? null
})

const pad = (n: number) => String(n).padStart(2, '0')
const code = (cell: MatrixCell) => `S${pad(cell.season)}E${pad(cell.episode)}`
const isPicked = (cell: MatrixCell) =>
  picked.value?.season === cell.season && picked.value.episode === cell.episode

function pick(cell: MatrixCell): void {
  picked.value = isPicked(cell) ? null : { season: cell.season, episode: cell.episode }
}

// 手机上一行放不下时，还能往哪边滑就在那边淡出一截，滑到头就收掉，不然看不出后面还有集
// （同海报墙的板块 rail）。桌面上一行会折行，放得下，不淡出。
const fades = ref<Record<number, { start: boolean; end: boolean }>>({})
const rowEls = new Map<number, HTMLElement>()
function measure(season: number, el: HTMLElement): void {
  const max = el.scrollWidth - el.clientWidth
  const next = { start: el.scrollLeft > 1, end: max - el.scrollLeft > 1 }
  const prev = fades.value[season]
  if (prev?.start === next.start && prev?.end === next.end) return
  fades.value = { ...fades.value, [season]: next }
}
function measureAll(): void {
  for (const [season, el] of rowEls) measure(season, el)
}
// 转屏、窗口变宽窄时重新算
const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measureAll)
function bindRow(season: number, el: unknown): void {
  const prev = rowEls.get(season)
  if (prev === el) return
  if (prev) observer?.unobserve(prev)
  if (el instanceof HTMLElement) {
    rowEls.set(season, el)
    observer?.observe(el)
  } else {
    rowEls.delete(season)
  }
}
watch(rows, measureAll, { flush: 'post' })
onMounted(measureAll)
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <div class="em">
    <p v-if="rows.length === 0" class="em-empty" data-test="matrix-empty">
      还没有季集记录：订阅跑过一轮、读到 TMDB 的集列表以后才有。
    </p>
    <template v-else>
      <ul class="em-legend" data-test="legend">
        <li v-for="c in counts" :key="c.state" :class="`is-${c.state}`">
          <i aria-hidden="true" />{{ c.label }} <span class="m-num">{{ c.count }}</span>
        </li>
      </ul>
      <div class="em-rows">
        <div v-for="row in rows" :key="row.season" class="em-row">
          <div class="em-season">
            <span class="em-season-name">{{ row.name }}</span>
            <span
              v-if="row.wanted > 0"
              class="em-season-count m-num"
              :data-season-count="row.season"
              >已保存 {{ row.saved }} / {{ row.wanted }}</span
            >
          </div>
          <div
            :ref="(el) => bindRow(row.season, el)"
            class="em-cells"
            :class="{ 'fade-start': fades[row.season]?.start, 'fade-end': fades[row.season]?.end }"
            role="group"
            :aria-label="row.name"
            :data-season-row="row.season"
            @scroll.passive="measure(row.season, $event.currentTarget as HTMLElement)"
          >
            <button
              v-for="cell in row.cells"
              :key="cell.episode"
              type="button"
              class="em-cell m-num"
              :class="[`is-${cell.state}`, { 'is-picked': isPicked(cell) }]"
              :data-cell="`${cell.season}-${cell.episode}`"
              :aria-label="`第 ${cell.season} 季第 ${cell.episode} 集：${cell.label}`"
              :aria-pressed="isPicked(cell)"
              :title="`${code(cell)} ${cell.label}`"
              @click="pick(cell)"
            >
              {{ cell.episode }}
            </button>
          </div>
        </div>
      </div>
      <dl v-if="pickedCell" class="em-detail" data-test="cell-detail">
        <div>
          <dt>{{ code(pickedCell) }}</dt>
          <dd>{{ pickedCell.label }}</dd>
        </div>
        <div v-if="pickedCell.item?.file_id">
          <dt>网盘文件</dt>
          <dd>
            <code>{{ pickedCell.item.file_id }}</code>
          </dd>
        </div>
        <div v-if="pickedCell.item?.artifact_id">
          <dt>STRM</dt>
          <dd>
            <code>{{ pickedCell.item.artifact_id }}</code>
          </dd>
        </div>
        <div v-if="pickedCell.item?.verified_at">
          <dt>核验时间</dt>
          <dd>{{ formatDateTime(pickedCell.item.verified_at) }}</dd>
        </div>
        <div v-if="pickedCell.state === 'waiting' && pickedCell.item?.expected_air_at">
          <dt>预计播出</dt>
          <dd>{{ formatDateTime(pickedCell.item.expected_air_at) }}</dd>
        </div>
      </dl>
      <p v-if="others.length > 0" class="em-others" data-test="other-seasons">
        {{ others.join('、') }} 不在选集范围。
      </p>
    </template>
  </div>
</template>

<style scoped>
.em {
  --em-strm: #8b5cf6;
  --em-saved: var(--state-success);
  --em-failed: var(--state-error);
  --em-unknown: var(--state-warning);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.em-empty,
.em-others {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.em-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--fs-xs);
  color: var(--m-text-2);
}
.em-legend li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.em-legend i {
  width: 10px;
  height: 10px;
  border-radius: 3px;
}
.em-rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.em-row {
  display: grid;
  grid-template-columns: 92px minmax(0, 1fr);
  align-items: start;
  gap: 10px;
}
.em-season {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding-top: 5px;
}
.em-season-name {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.em-season-count {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
  white-space: nowrap;
}
.em-cells {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.em-cell {
  width: 30px;
  height: 28px;
  padding: 0;
  border-radius: 6px;
  border: 1px solid transparent;
  font: inherit;
  font-size: 11px;
  font-weight: 600;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  cursor: pointer;
}
.em-cell:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.em-cell.is-picked {
  box-shadow: 0 0 0 2px var(--accent);
}
.em-legend .is-strm i,
.em-cell.is-strm {
  background: color-mix(in srgb, var(--em-strm) 70%, transparent);
  color: #fff;
}
.em-legend .is-saved i,
.em-cell.is-saved {
  background: color-mix(in srgb, var(--em-saved) 60%, transparent);
  color: #fff;
}
.em-legend .is-strm_failed i,
.em-cell.is-strm_failed {
  background: color-mix(in srgb, var(--em-saved) 45%, transparent);
  border-color: var(--em-failed);
  color: #fff;
}
.em-legend .is-unknown i,
.em-cell.is-unknown {
  background: color-mix(in srgb, var(--em-unknown) 55%, transparent);
  color: #111;
}
.em-legend .is-waiting i,
.em-cell.is-waiting {
  background: transparent;
  border: 1px dashed var(--m-line-2);
  color: var(--m-text-3);
}
.em-legend .is-missing i,
.em-cell.is-missing {
  background: color-mix(in srgb, var(--em-failed) 22%, transparent);
  border-color: color-mix(in srgb, var(--em-failed) 45%, transparent);
  color: var(--m-text);
}
.em-legend .is-excluded i,
.em-cell.is-excluded {
  background: var(--m-fill-1);
  color: var(--m-text-3);
  opacity: 0.55;
}
.em-detail {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin: 0;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
  border: 1px solid var(--m-line);
  font-size: var(--fs-sm);
}
.em-detail div {
  display: flex;
  gap: 8px;
  align-items: baseline;
}
.em-detail dt {
  color: var(--m-text-3);
}
.em-detail dd {
  margin: 0;
  color: var(--m-text);
}
@media (max-width: 768px) {
  .em-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 4px;
  }
  .em-season {
    flex-direction: row;
    align-items: baseline;
    gap: 8px;
    padding-top: 0;
  }
  .em-cells {
    flex-wrap: nowrap;
    overflow-x: auto;
    padding-bottom: 4px;
    --em-fade-start: 0px;
    --em-fade-end: 0px;
    -webkit-mask-image: linear-gradient(
      90deg,
      transparent,
      #000 var(--em-fade-start),
      #000 calc(100% - var(--em-fade-end)),
      transparent
    );
    mask-image: linear-gradient(
      90deg,
      transparent,
      #000 var(--em-fade-start),
      #000 calc(100% - var(--em-fade-end)),
      transparent
    );
  }
  .em-cells.fade-start {
    --em-fade-start: 28px;
  }
  .em-cells.fade-end {
    --em-fade-end: 40px;
  }
  .em-cell {
    flex-shrink: 0;
  }
}
</style>
