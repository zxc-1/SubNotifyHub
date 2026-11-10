<script setup lang="ts">
// features/dedup/components/CleanPlanPreview.vue —— 清理预览：逐个版本列出后端计划会做什么
// 保留版本 → 不做任何操作；被选中的 → 按计划的远端 / 本地动作；没选中的 → 不动。
// 计划里不可执行的文件如实列出、执行时跳过，不阻断其余文件。
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import LocationBadge from '@/features/media/components/LocationBadge.vue'
import QualityBadges from '@/features/media/components/QualityBadges.vue'
import type { QualityTags } from '@/features/media/quality'
import type { CleanPlan, GroupFile } from '../api'
import { describePlanItem, type CleanPlanItemView } from '../cleanPlanView'
import { isRecommendedFile, storageLocation, versionTags, type StorageLocation } from '../groupView'
import { formatBytes } from '../utils'

const props = defineProps<{
  /** 已按 sortVersions 排好序 */
  files: GroupFile[]
  plan: CleanPlan
  recommendedId: string | null
}>()

type Tone = 'keep' | 'ok' | 'block' | 'skip'
interface Row {
  id: string
  tone: Tone
  action: string
  note: string
  name: string
  size: number
  loc: StorageLocation | null
  tags: Partial<QualityTags>
}

const ICON: Record<Tone, string> = { keep: 'shield', ok: 'trash', block: 'alert', skip: 'minus' }

const rows = computed<Row[]>(() => {
  const planned = new Map(((props.plan.items ?? []) as unknown as CleanPlanItemView[]).map((it) => [it.file_id, it]))
  const out: Row[] = props.files.map((f) => {
    const base = { id: f.file_id, name: f.title || f.name || f.path, size: f.size, loc: storageLocation(f), tags: versionTags(f) }
    const item = planned.get(f.file_id)
    planned.delete(f.file_id)
    if (item) return { ...base, ...describePlanItem(item) }
    if (isRecommendedFile(f, props.recommendedId)) return { ...base, tone: 'keep', action: '保留', note: '保留的版本，不做任何操作' }
    return { ...base, tone: 'skip', action: '不动', note: '没有勾选清理，保持原样' }
  })
  // 计划里有、但当前组详情里已经没有的文件（极少见）：照样列出，不吞掉
  for (const item of planned.values()) {
    out.push({ id: item.file_id, name: item.file_id, size: Number(item.size_bytes ?? 0), loc: null, tags: {}, ...describePlanItem(item) })
  }
  return out
})

const blockedCount = computed(() => rows.value.filter((r) => r.tone === 'block').length)
</script>

<template>
  <ul class="pv-list">
    <li v-for="r in rows" :key="r.id" class="pv-row" :class="`is-${r.tone}`" :data-file-id="r.id">
      <span class="pv-icon" aria-hidden="true"><Icon :name="ICON[r.tone]" :size="15" /></span>
      <div class="pv-main">
        <div class="pv-top">
          <LocationBadge v-if="r.loc" v-bind="r.loc" />
          <QualityBadges :tags="r.tags" />
          <span class="pv-size m-num">{{ formatBytes(r.size) }}</span>
        </div>
        <p class="pv-name" :title="r.name">{{ r.name }}</p>
        <b class="pv-action">{{ r.action }}</b>
        <small class="pv-note">{{ r.note }}</small>
      </div>
    </li>
  </ul>
  <p v-if="blockedCount" class="pv-warn" role="note">
    <Icon name="alert" :size="14" />有 {{ blockedCount }} 个文件无法自动清理，会被跳过，不影响其余文件。
  </p>
</template>

<style scoped>
.pv-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pv-row {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr);
  gap: 12px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--m-line);
  background: var(--m-fill-1);
}
.pv-icon {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  color: var(--m-text-2);
  background: var(--m-fill-2);
}
.pv-row.is-keep .pv-icon {
  color: var(--state-success);
}
.pv-row.is-ok .pv-icon {
  color: var(--m-text);
}
.pv-row.is-block {
  background: color-mix(in srgb, var(--state-warning) 6%, transparent);
  border-color: color-mix(in srgb, var(--state-warning) 26%, transparent);
}
.pv-row.is-block .pv-icon {
  color: var(--state-warning);
}
.pv-row.is-skip {
  opacity: 0.7;
}
.pv-main {
  min-width: 0;
}
.pv-top {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.pv-top :deep(.m-qrow) {
  flex: 1;
}
.pv-size {
  margin-left: auto;
  flex-shrink: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.pv-name {
  margin: 6px 0 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.pv-action {
  display: block;
  margin-top: 6px;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.pv-row.is-block .pv-action {
  color: var(--state-warning);
}
.pv-note {
  display: block;
  margin-top: 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.pv-warn {
  margin: 14px 0 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.pv-warn :deep(svg) {
  flex-shrink: 0;
  color: var(--state-warning);
}
</style>
