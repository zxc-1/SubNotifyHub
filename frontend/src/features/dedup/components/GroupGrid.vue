<script setup lang="ts">
// features/dedup/components/GroupGrid.vue —— 重复组卡片网格 + 海报懒加载 + 分页
// 旧版蓝本：static/admin_dedup/src/pages/duplicates/groupGrid.js

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import EmptyState from '@/components/EmptyState.vue'
import { useVirtualList } from '@/composables/useVirtualList'
import { useDedupStore } from '../store'
import type { GroupListItem } from '../api'
import { formatBytes, formatNumber, matchTypeLabel } from '../utils'

const store = useDedupStore()
const { groups } = storeToRefs(store)

const rootRef = ref<HTMLElement | null>(null)
const gridItemHeight = ref(312)
const gridItemsPerRow = ref(1)
let observer: IntersectionObserver | null = null
let gridResizeObserver: ResizeObserver | null = null
const {
  containerRef: virtualGroupContainerRef,
  containerStyle: virtualGroupContainerStyle,
  wrapperStyle: virtualGroupWrapperStyle,
  visibleItems: virtualGroups,
} = useVirtualList<GroupListItem>({
  items: computed(() => groups.value.items),
  itemHeight: gridItemHeight,
  itemGap: computed(() => (groups.value.density === 'compact' ? 6 : 16)),
  itemsPerRow: gridItemsPerRow,
  overscan: computed(() => (groups.value.density === 'compact' ? 8 : 4)),
})

function updateGridColumns(el = virtualGroupContainerRef.value): void {
  if (groups.value.density === 'compact') {
    gridItemsPerRow.value = 1
    gridItemHeight.value = 80
    return
  }
  if (!el) {
    gridItemsPerRow.value = 1
    gridItemHeight.value = 312
    return
  }
  const minWidth = 176
  const gap = 16
  const width = el.clientWidth || 0
  const columns = Math.max(1, Math.floor((width + gap) / (minWidth + gap)))
  const cardWidth = Math.max(minWidth, (width - (columns - 1) * gap) / columns)
  gridItemsPerRow.value = columns
  gridItemHeight.value = Math.ceil(cardWidth * 1.5 + 58)
}

function bindGridResizeObserver(el: HTMLElement | null): void {
  gridResizeObserver?.disconnect()
  gridResizeObserver = null
  if (!el || typeof ResizeObserver === 'undefined') {
    updateGridColumns(el)
    return
  }
  updateGridColumns(el)
  gridResizeObserver = new ResizeObserver(() => updateGridColumns(el))
  gridResizeObserver.observe(el)
}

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

function ensureObserver(): void {
  if (observer || typeof IntersectionObserver === 'undefined') return
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        const img = entry.target as HTMLImageElement
        const src = img.getAttribute('data-src')
        if (src) {
          img.src = src
          img.onload = () => img.classList.add('loaded')
          img.onerror = () => {
            img.style.display = 'none'
          }
        }
        observer?.unobserve(img)
      }
    },
    { rootMargin: '200px' },
  )
}

function bindThumbs(): void {
  if (!rootRef.value || !observer) return
  rootRef.value.querySelectorAll<HTMLImageElement>('img[data-src]').forEach((img) => {
    if (!img.classList.contains('observed')) {
      img.classList.add('observed')
      observer!.observe(img)
    }
  })
}

watch(
  () => groups.value.items,
  () => {
    void Promise.resolve().then(bindThumbs)
  },
  { deep: false },
)
watch(virtualGroupContainerRef, bindGridResizeObserver, { flush: 'post' })
watch(
  () => groups.value.density,
  () => updateGridColumns(),
)

onMounted(() => {
  ensureObserver()
  bindThumbs()
})
onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
  gridResizeObserver?.disconnect()
  gridResizeObserver = null
})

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
</script>

<template>
  <div
    ref="rootRef"
    id="groupGridRoot"
    class="dedup-group-grid dedup-group-grid-virtual"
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
    <div
      v-else
      ref="virtualGroupContainerRef"
      class="dedup-group-grid-scroll"
      :style="virtualGroupContainerStyle"
    >
      <div class="dedup-group-grid-window" :style="virtualGroupWrapperStyle">
        <article
          v-for="{ data: g } in virtualGroups"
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
      </div>
    </div>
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
.dedup-group-grid-virtual {
  display: block;
}
.dedup-group-grid-scroll {
  width: 100%;
  scrollbar-width: none;
  -ms-overflow-style: none;
}
.dedup-group-grid-scroll::-webkit-scrollbar {
  display: none;
}
.dedup-group-grid-window {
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
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
.dedup-group-grid-virtual.density-compact {
  display: block;
}
.dedup-group-grid.density-compact .dedup-group-grid-window {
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
</style>
