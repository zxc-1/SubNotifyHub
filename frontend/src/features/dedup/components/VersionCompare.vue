<script setup lang="ts">
// features/dedup/components/VersionCompare.vue —— 组详情的版本对比表
// 每个版本一列：列头是「保留」单选（组内只能有一个）和「清理」勾选（非保留版本默认勾选，可取消以一并留下）。
// 行依次为分辨率、HDR、编码、来源、音轨、大小、质量分；保留列淡绿底，悬停质量分看各项得分。
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import LocationBadge from '@/features/media/components/LocationBadge.vue'
import type { QualityTags } from '@/features/media/quality'
import type { GroupFile } from '../api'
import { formatBytes } from '../utils'
import { isRecommendedFile, storageLocation, versionTags } from '../groupView'

const props = defineProps<{
  /** 已按 sortVersions 排好序 */
  files: GroupFile[]
  recommendedId: string | null
  selected: Set<string>
  busy?: boolean
}>()
const emit = defineEmits<{ keep: [fileId: string]; toggle: [fileId: string] }>()

const columns = computed(() =>
  props.files.map((f, i) => {
    const score = typeof f.quality_score === 'number' ? f.quality_score : null
    return {
      f,
      label: `版本 ${i + 1}`,
      keep: isRecommendedFile(f, props.recommendedId),
      loc: storageLocation(f),
      tags: versionTags(f),
      score,
      scorePct: score == null ? 0 : Math.max(0, Math.min(100, score)),
      breakdown: breakdownText(f),
    }
  }),
)

// 文件名里没有 HDR 标记时按 SDR 计（与后端评分口径一致）
const ROWS: Array<{ label: string; value: (t: QualityTags, f: GroupFile) => string }> = [
  { label: '分辨率', value: (t) => t.res ?? '—' },
  { label: 'HDR', value: (t) => t.hdr ?? 'SDR' },
  { label: '编码', value: (t) => t.codec ?? '—' },
  { label: '来源', value: (t) => t.source ?? '—' },
  { label: '音轨', value: (t) => t.audio ?? '—' },
  { label: '大小', value: (_t, f) => formatBytes(f.size) },
]

function breakdownText(f: GroupFile): string {
  const details = f.score_breakdown?.details
  if (!details) return ''
  return Object.entries(details)
    .map(([k, v]) => `${k} ${Number(v).toFixed(1).replace(/\.0$/, '')}`)
    .join(' · ')
}

function onKeep(fileId: string, isKeep: boolean): void {
  if (!isKeep && !props.busy) emit('keep', fileId)
}
</script>

<template>
  <div class="vc-scroll">
    <table class="vc-table" :style="{ '--vc-cols': columns.length }">
      <caption class="sr-only">版本对比：每列一个版本，列头选择保留哪个、清理哪些</caption>
      <thead>
        <tr>
          <td class="vc-corner" />
          <th
            v-for="c in columns"
            :key="c.f.file_id"
            scope="col"
            class="vc-head"
            :class="{ 'is-keep': c.keep }"
            :data-file-id="c.f.file_id"
          >
            <div class="vc-head-top">
              <span class="vc-index">{{ c.label }}</span>
              <LocationBadge v-bind="c.loc" />
            </div>
            <button
              type="button"
              class="vc-keep"
              :class="{ 'is-on': c.keep }"
              :aria-pressed="c.keep"
              :disabled="busy && !c.keep"
              @click="onKeep(c.f.file_id, c.keep)"
            >
              <i aria-hidden="true" />保留<span class="sr-only">{{ c.label }}</span>
            </button>
            <label v-if="!c.keep" class="vc-clean">
              <input
                type="checkbox"
                class="file-check"
                :checked="selected.has(c.f.file_id)"
                :disabled="busy"
                @change="emit('toggle', c.f.file_id)"
              />清理<span class="sr-only">{{ c.label }}</span>
            </label>
            <span v-else class="vc-clean is-muted"><Icon name="shield" :size="12" />不清理</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in ROWS" :key="row.label">
          <th scope="row" class="vc-label">{{ row.label }}</th>
          <td v-for="c in columns" :key="c.f.file_id" class="vc-cell" :class="{ 'is-keep': c.keep }">
            {{ row.value(c.tags, c.f) }}
          </td>
        </tr>
        <tr>
          <th scope="row" class="vc-label">质量分</th>
          <td
            v-for="c in columns"
            :key="c.f.file_id"
            class="vc-cell"
            :class="{ 'is-keep': c.keep }"
            :title="c.breakdown || undefined"
          >
            <span class="vc-score">
              <b class="m-num">{{ c.score == null ? '—' : Math.round(c.score) }}</b>
              <span class="vc-bar" aria-hidden="true"><i :style="{ width: `${c.scorePct}%` }" /></span>
            </span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.vc-scroll {
  /* 不透明底：版本多到横向滚动时，固定的行名列要能盖住滑到下面的列 */
  --vc-bg: linear-gradient(var(--m-fill-1), var(--m-fill-1)), var(--surface-1);
  overflow-x: auto;
  border: 1px solid var(--m-line);
  border-radius: var(--radius-lg);
  background: var(--vc-bg);
  scrollbar-width: thin;
}
.vc-table {
  width: 100%;
  min-width: calc(76px + var(--vc-cols) * 116px);
  /* separate：sticky 单元格自带边框，collapse 下边框归表格绘制、会被固定列盖掉 */
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: var(--fs-sm);
}
.vc-corner,
.vc-label {
  position: sticky;
  left: 0;
  z-index: 1;
  width: 76px;
  background: var(--vc-bg);
  box-shadow: inset -1px 0 0 var(--m-line);
}
.vc-table th,
.vc-table td {
  padding: 9px 12px;
  text-align: left;
  vertical-align: middle;
  border-top: 1px solid var(--m-line);
}
.vc-table thead th,
.vc-table thead td {
  border-top: 0;
}
.vc-label {
  font-weight: 500;
  color: var(--m-text-3);
}
.vc-head {
  vertical-align: top;
  font-weight: 400;
  background: var(--m-fill-1);
}
.vc-head-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 8px;
}
.vc-index {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--m-text-3);
  white-space: nowrap;
}
.vc-head.is-keep,
.vc-cell.is-keep {
  background: color-mix(in srgb, var(--state-success) 7%, transparent);
}
.vc-cell {
  color: var(--m-text-2);
  overflow-wrap: anywhere;
}
.vc-cell.is-keep {
  color: var(--m-text);
  font-weight: 500;
}
/* 「保留」：圆点单选外观的按钮（组内互斥，选中后由后端改推荐版本） */
.vc-keep.vc-keep {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 2px 0;
  font: inherit;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
  background: none;
  border: 0;
  cursor: pointer;
}
.vc-keep.vc-keep:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}
.vc-keep.vc-keep:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 4px;
}
.vc-keep i {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  border: 1.5px solid var(--m-line-2);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}
.vc-keep.is-on {
  color: var(--m-text);
  cursor: default;
}
.vc-keep.is-on i {
  border-color: var(--state-success);
}
.vc-keep.is-on i::after {
  content: '';
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-success);
  box-shadow: 0 0 8px var(--state-success);
}
.vc-clean {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  cursor: pointer;
}
.vc-clean input {
  width: 14px;
  height: 14px;
  margin: 0;
  accent-color: var(--m-text-2);
  cursor: pointer;
}
.vc-clean.is-muted {
  color: var(--m-text-3);
  cursor: default;
}
.vc-score {
  display: flex;
  align-items: center;
  gap: 8px;
}
.vc-score b {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}
.vc-bar {
  flex: 1;
  height: 4px;
  border-radius: 4px;
  overflow: hidden;
  background: var(--m-fill-2);
}
.vc-bar i {
  display: block;
  height: 100%;
  background: var(--m-text-3);
}
.vc-cell.is-keep .vc-bar i {
  background: var(--state-success);
}

/* 手机：收窄列宽，常见的 3 个版本在 360px 宽也能一屏放下；列头的序号与位置改为上下排 */
@media (max-width: 480px) {
  .vc-table {
    min-width: calc(60px + var(--vc-cols) * 84px);
  }
  .vc-corner,
  .vc-label {
    width: 60px;
  }
  .vc-table th,
  .vc-table td {
    padding: 8px;
  }
  .vc-head-top {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
    margin-bottom: 6px;
  }
}
</style>
