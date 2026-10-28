<script setup lang="ts">
// features/dedup/components/GroupCard.vue —— 重复组卡片
// 不打开抽屉就能看出「留哪个、删哪个、为什么」：片名 + 年份、可释放空间、保留 / 可释放比例、每个版本一行。
import { computed } from 'vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import QualityBadges from '@/features/media/components/QualityBadges.vue'
import LocationBadge from '@/features/media/components/LocationBadge.vue'
import Icon from '@/components/Icon.vue'
import type { DedupMediaInfo, GroupListItem } from '../api'
import { formatBytes, matchTypeLabel } from '../utils'
import { episodeMarker, groupDisplay, isRecommendedFile, sortVersions, storageLocation, versionTags } from '../groupView'

const props = defineProps<{ group: GroupListItem; media?: DedupMediaInfo; compact?: boolean }>()
const emit = defineEmits<{ open: [groupId: string] }>()

const g = computed(() => props.group)
const view = computed(() => groupDisplay(g.value, props.media))
const episode = computed(() => episodeMarker(g.value))
const isTv = computed(() => !!episode.value || g.value.media_type === 'tv' || g.value.media_type === 'series')
const similar = computed(() => g.value.match_type === 'similarity')
const reclaim = computed(() => {
  const [value, unit] = formatBytes(g.value.reclaimable_size).split(' ')
  return { value, unit: unit ?? '' }
})
// 保留 / 可释放比例条：保留部分在左（浅），可释放部分在右（accent）
const keepPct = computed(() => {
  const total = Number(g.value.total_size || 0)
  return total > 0 ? Math.round(((total - Number(g.value.reclaimable_size || 0)) / total) * 100) : 0
})
const versions = computed(() => {
  const rid = g.value.recommended_file_id ?? null
  return sortVersions(g.value.files ?? [], rid).map((f) => ({ f, keep: isRecommendedFile(f, rid), tags: versionTags(f), loc: storageLocation(f) }))
})
const ariaLabel = computed(
  () => `${view.value.title}${view.value.year ? ` ${view.value.year}` : ''} · ${g.value.file_count} 个版本 · 可释放 ${formatBytes(g.value.reclaimable_size)}`,
)

function onKey(e: KeyboardEvent): void {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    emit('open', g.value.group_id)
  }
}
</script>

<template>
  <article
    class="dedup-group-card m-card is-interactive"
    :class="{ 'is-compact': compact }"
    :data-group-id="g.group_id"
    tabindex="0"
    role="button"
    :aria-label="ariaLabel"
    @click="emit('open', g.group_id)"
    @keydown="onKey"
  >
    <MediaPoster class="gc-poster" :src="view.poster" :kind="isTv ? 'tv' : 'movie'" :alt="view.title" />
    <div class="gc-main">
      <header class="gc-head">
        <div class="gc-title">
          <h3 :title="g.representative_title">
            {{ view.title }}<span v-if="view.year" class="gc-year">{{ view.year }}</span>
            <span v-if="episode" class="gc-ep" data-test="episode-marker">{{ episode }}</span>
          </h3>
          <p class="gc-meta">
            <span>{{ isTv ? '剧集单集' : '电影' }}</span><i>·</i><span>{{ g.file_count }} 个版本</span><i>·</i>
            <span :class="{ 'is-warn': similar }">{{ matchTypeLabel(g.match_type) }}{{ similar ? ' · 需核对' : '' }}</span>
          </p>
        </div>
        <div class="gc-reclaim">
          <b class="m-num">{{ reclaim.value }}<small>{{ reclaim.unit }}</small></b>
          <span>可释放</span>
        </div>
      </header>
      <div class="gc-bar" :title="`保留 ${keepPct}% · 可释放 ${100 - keepPct}%`" aria-hidden="true">
        <i class="is-keep" :style="{ width: `${keepPct}%` }" />
        <i class="is-free" />
      </div>
      <ul v-if="versions.length && !compact" class="gc-versions">
        <li v-for="v in versions" :key="v.f.file_id" :class="{ 'is-keep': v.keep }">
          <span class="gc-mark">
            <template v-if="v.keep"><Icon name="check" :size="13" />保留</template>
            <template v-else>可清理</template>
          </span>
          <QualityBadges :tags="v.tags" />
          <span class="gc-size m-num">{{ formatBytes(v.f.size) }}</span>
          <LocationBadge v-bind="v.loc" />
        </li>
      </ul>
    </div>
  </article>
</template>

<style scoped>
.dedup-group-card {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 18px;
  padding: 16px 18px 16px 16px;
  min-width: 0;
}
.gc-poster {
  width: 88px;
  align-self: start;
}
.gc-main {
  min-width: 0;
}
.gc-head {
  display: flex;
  align-items: flex-start;
  gap: 14px;
}
.gc-title {
  flex: 1;
  min-width: 0;
}
.gc-title h3 {
  font-size: var(--fs-lg);
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--m-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.gc-year {
  margin-left: 8px;
  font-size: 0.82em;
  font-weight: 500;
  color: var(--m-text-3);
}
.gc-ep {
  margin-left: 8px;
  padding: 2px 7px;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.02em;
  vertical-align: 2px;
  color: var(--m-text-2);
  background: var(--m-fill-3);
}
.gc-meta {
  margin-top: 3px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.gc-meta i {
  margin: 0 6px;
  font-style: normal;
  opacity: 0.5;
}
.gc-meta .is-warn {
  color: var(--state-warning);
}
.gc-reclaim {
  flex-shrink: 0;
  text-align: right;
}
.gc-reclaim b {
  display: block;
  font-size: 22px;
  font-weight: 600;
  line-height: 1.1;
  letter-spacing: -0.03em;
  color: var(--m-text);
}
.gc-reclaim small {
  margin-left: 2px;
  font-size: var(--fs-sm);
  font-weight: 500;
  letter-spacing: 0;
  color: var(--m-text-2);
}
.gc-reclaim span {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
/* 保留 / 可释放比例条：两段并排不重叠（半透明色叠在一起会糊成一色），保留中性、可释放 accent */
.gc-bar {
  display: flex;
  gap: 2px;
  height: 3px;
  margin: 12px 0 10px;
  overflow: hidden;
}
.gc-bar i {
  border-radius: 3px;
}
.gc-bar .is-keep {
  flex-shrink: 0;
  background: color-mix(in srgb, var(--m-text-3) 55%, transparent);
}
.gc-bar .is-free {
  flex: 1;
  background: color-mix(in srgb, var(--accent-2) 60%, transparent);
}
.gc-versions {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.gc-versions li {
  display: grid;
  grid-template-columns: 58px minmax(0, 1fr) 72px 56px;
  align-items: center;
  gap: 10px;
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.gc-versions li.is-keep {
  color: var(--m-text);
  background: var(--m-fill-1);
}
.gc-mark {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.is-keep .gc-mark {
  font-weight: 600;
}
.is-keep .gc-mark :deep(svg) {
  color: var(--state-success);
}
.gc-size {
  text-align: right;
}
/* 紧凑：小海报 + 一行信息，不列版本 */
.dedup-group-card.is-compact {
  grid-template-columns: 44px minmax(0, 1fr);
  gap: 14px;
  padding: 10px 14px 10px 10px;
}
.is-compact .gc-poster {
  width: 44px;
}
.is-compact .gc-bar {
  margin: 8px 0 0;
}
.is-compact .gc-reclaim b {
  font-size: var(--fs-lg);
}
@media (max-width: 768px) {
  .dedup-group-card {
    grid-template-columns: 64px minmax(0, 1fr);
    gap: 12px;
    padding: 12px;
  }
  .gc-poster {
    width: 64px;
  }
  .gc-versions li {
    grid-template-columns: 50px minmax(0, 1fr) 62px;
  }
  .gc-versions li :deep(.m-loc) {
    display: none;
  }
}
</style>
