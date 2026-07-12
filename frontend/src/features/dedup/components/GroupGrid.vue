<script setup lang="ts">
// features/dedup/components/GroupGrid.vue —— 重复组卡片网格 + 海报懒加载 + 分页
// 旧版蓝本：static/admin_dedup/src/pages/duplicates/groupGrid.js

import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import EmptyState from '@/components/EmptyState.vue'
import { useDedupStore } from '../store'
import type { GroupListItem } from '../api'
import { formatBytes, formatNumber, matchTypeLabel } from '../utils'

const store = useDedupStore()
const { groups } = storeToRefs(store)
const gridRoot = ref<HTMLElement | null>(null)
let resizeObserver: ResizeObserver | null = null
const preferredPageSize = 50

const totalPages = computed(() =>
  Math.max(1, Math.ceil(groups.value.total / Math.max(1, groups.value.page_size))),
)

function placeholder(title: string | undefined): string {
  const t = String(title || '').trim()
  return t ? t.slice(0, 2) : '?'
}

function matchTag(g: GroupListItem): { cls: string; label: string } {
  const label = matchTypeLabel(g.match_type) || '相似'
  if (g.match_type === 'exact') return { cls: 'success', label }
  if (g.match_type === 'media_id') return { cls: 'info', label }
  return { cls: '', label }
}

function thumbUrl(fileId: string): string {
  return store.api.files.thumbnailUrl(fileId)
}

function posterFor(g: GroupListItem): string {
  if (g.poster_url) return String(g.poster_url)
  const files = (g as { files?: Array<{ file_id?: string }> }).files
  const fid = files && files[0] ? files[0].file_id : ''
  return fid ? thumbUrl(fid) : ''
}

function episodeMarker(g: GroupListItem): string {
  const match = String(g.representative_title || '').match(/S\d{1,3}[\s._-]*E\d{1,4}/i)
  return match ? match[0].replace(/[\s._-]+/g, '').toUpperCase() : ''
}

function onOpen(gid: string): void {
  void store.openGroup(gid)
}
function onKey(e: KeyboardEvent, gid: string): void {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    onOpen(gid)
  }
}
function prev(): void {
  if (groups.value.page > 1) store.setGroupsPage(groups.value.page - 1)
}
function next(): void {
  if (groups.value.page < totalPages.value) store.setGroupsPage(groups.value.page + 1)
}

function syncPageSizeToColumns(): void {
  const root = gridRoot.value
  if (!root || groups.value.density === 'compact') return
  const columns = getComputedStyle(root).gridTemplateColumns.split(/\s+/).filter(Boolean).length
  if (columns < 2) return
  const pageSize = Math.max(columns, Math.floor(preferredPageSize / columns) * columns)
  store.setGroupsPageSize(pageSize)
}

onMounted(() => {
  void nextTick(syncPageSizeToColumns)
  resizeObserver = new ResizeObserver(syncPageSizeToColumns)
  if (gridRoot.value) resizeObserver.observe(gridRoot.value)
})

onBeforeUnmount(() => resizeObserver?.disconnect())
watch(() => groups.value.density, () => void nextTick(syncPageSizeToColumns))
</script>

<template>
  <div
    id="groupGridRoot"
    ref="gridRoot"
    class="dedup-group-grid"
    :class="{
      'density-compact': groups.density === 'compact',
      'density-card': groups.density !== 'compact',
      'is-loading': groups.loading,
    }"
  >
    <EmptyState
      v-if="!groups.items.length && !groups.loading"
      class="empty-state"
      style="grid-column: 1 / -1"
      title="没有发现重复"
      description="试试扩大扫描范围，或检查筛选条件"
    />
    <template v-else>
      <article
        v-for="g in groups.items"
        :key="g.group_id"
        class="dedup-group-card"
        :class="{ recommended: !!g.recommended_file_id }"
        :data-group-id="g.group_id"
        tabindex="0"
        role="button"
        :aria-label="`${g.representative_title || '未命名'} · ${g.file_count} 个文件`"
        @click="onOpen(g.group_id)"
        @keydown="onKey($event, g.group_id)"
      >
        <div class="dedup-group-poster">
          <span class="placeholder">{{ placeholder(g.representative_title) }}</span>
          <img v-if="posterFor(g)" :src="posterFor(g)" alt="" loading="lazy" />
          <div class="dedup-group-badge">{{ g.file_count }} 文件</div>
          <div v-if="episodeMarker(g)" class="dedup-group-episode" data-test="episode-marker">
            {{ episodeMarker(g) }}
          </div>
          <div class="dedup-group-tag-strip">
            <span class="chip" :class="matchTag(g).cls">{{ matchTag(g).label }}</span>
          </div>
        </div>
        <div class="dedup-group-info">
          <div class="dedup-group-title" :title="g.representative_title">
            {{ g.representative_title || '(未命名)' }}
          </div>
          <div class="dedup-group-meta">
            <span>{{ formatBytes(g.total_size) }}</span>
            <span class="release">+{{ formatBytes(g.reclaimable_size) }}</span>
          </div>
        </div>
      </article>
    </template>
  </div>

  <div v-if="groups.total > 0" id="groupGridPager" class="dedup-pager">
    <button
      type="button"
      class="btn btn-secondary btn-sm"
      :disabled="groups.page <= 1"
      @click="prev"
    >
      上一页
    </button>
    <span class="pager-info">
      {{ groups.page }} / {{ totalPages }} · 共 {{ formatNumber(groups.total) }}
    </span>
    <button
      type="button"
      class="btn btn-secondary btn-sm"
      :disabled="groups.page >= totalPages"
      @click="next"
    >
      下一页
    </button>
  </div>
</template>

<style scoped>
/* 重复组卡片网格私有样式（原 dedup.css duplicates 段 .dedup-group-* 全家 + compact density 迁入，去 .legacy-page-dedup 前缀）。
   .chip / .empty-state 为共享原子；.dedup-pager / .pager-info 为本页分页器，定义留 dedup.css 全局层。 */
.dedup-group-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(var(--dedup-thumb-w), 1fr));
  gap: 16px;
}
.dedup-group-card {
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow: hidden;
  cursor: pointer;
  position: relative;
  transition: all var(--motion-fast) var(--easing);
  display: flex;
  flex-direction: column;
}
.dedup-group-card:hover {
  border-color: color-mix(in srgb, var(--accent) 40%, transparent);
  transform: translateY(-2px);
  box-shadow: 0 14px 30px rgba(0, 0, 0, 0.3);
}
.dedup-group-card.recommended {
  box-shadow: inset 0 2px 0 0 var(--accent);
}
.dedup-group-poster {
  position: relative;
  aspect-ratio: 2 / 3;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--accent) 8%, transparent), color-mix(in srgb, var(--accent-2) 4%, transparent)), var(--surface-2);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dedup-group-poster img {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  z-index: 1;
}
.dedup-group-poster .placeholder {
  position: relative;
  z-index: 0;
  font-size: 36px;
  font-weight: 700;
  color: var(--faint);
  letter-spacing: -1px;
  opacity: 0.55;
}
.dedup-group-badge {
  position: absolute;
  z-index: 2;
  top: 8px;
  right: 8px;
  padding: 3px 8px;
  background: rgba(0, 0, 0, 0.62);
  color: #fff;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
.dedup-group-episode {
  position: absolute;
  z-index: 2;
  top: 8px;
  left: 8px;
  padding: 4px 9px;
  border: 1px solid color-mix(in srgb, var(--accent) 55%, transparent);
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--accent) 78%, rgba(0, 0, 0, 0.72));
  color: #fff;
  font-size: var(--fs-sm);
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.04em;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.32);
}
.dedup-group-tag-strip {
  position: absolute;
  z-index: 2;
  left: 8px;
  bottom: 8px;
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
/* 徽章压在明亮海报上：全局 .chip 的半透明白底 + 灰字会糊成一片。
   叠一层深色底衬 + 提亮文字/描边，与右上角「N 文件」角标一致可读。 */
.dedup-group-tag-strip .chip {
  height: 22px;
  padding: 0 8px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: #fff;
  background: rgba(0, 0, 0, 0.62);
  border-color: rgba(255, 255, 255, 0.22);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
.dedup-group-tag-strip .chip.success {
  color: #fff;
  background: color-mix(in srgb, var(--state-success) 72%, rgba(0, 0, 0, 0.62));
  border-color: color-mix(in srgb, var(--state-success) 55%, transparent);
}
.dedup-group-tag-strip .chip.info {
  color: #fff;
  background: color-mix(in srgb, var(--state-info) 72%, rgba(0, 0, 0, 0.62));
  border-color: color-mix(in srgb, var(--state-info) 55%, transparent);
}
.dedup-group-info {
  padding: 10px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.dedup-group-title {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  min-height: 2.6em;
}
.dedup-group-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: var(--fs-sm);
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.dedup-group-meta .release {
  color: var(--accent-text);
  font-weight: 600;
}
.dedup-group-grid.density-compact {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.dedup-group-grid.density-compact .dedup-group-card {
  flex-direction: row;
  align-items: center;
  padding: 8px 12px;
}
.dedup-group-grid.density-compact .dedup-group-poster {
  width: 48px;
  height: 64px;
  flex: none;
  border-radius: 6px;
  aspect-ratio: auto;
}
.dedup-group-grid.density-compact .dedup-group-info {
  flex: 1;
  padding: 0 0 0 12px;
}
.dedup-group-grid.density-compact .dedup-group-title {
  display: block;
  min-height: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
