<script setup lang="ts">
// features/crawler/WallPage.vue —— 旧版蓝本：templates/pages/admin_crawler.html #page-wall
// 结构：.legacy-page-crawler > .page#page-wall > .page-inner > [page-header + filter-bar-compact + poster-grid + empty-state + pager + posterModal]

import '@/styles/shared-base.css'
import './crawler.css'
import './crawler-subnav.css'

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useDialogA11y } from '@/composables/useDialogA11y'
import { useDebouncedSync } from '@/composables/useDebouncedSync'

import CrawlerTabSeg from './components/CrawlerTabSeg.vue'
import CrawlerSettingsModal from './components/CrawlerSettingsModal.vue'
import PosterGrid from './components/PosterGrid.vue'
import { useCrawlerStore } from './store'
import { canDeliver, deliverLabel, formatTime, paginate } from './utils'
import type { Poster } from './api'

const store = useCrawlerStore()
const toast = useToast()
const { wall, filteredPosters, totalPages } = storeToRefs(store)

const SOURCE_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'sht', label: 'SHT' },
  { value: 't66y', label: 'T66Y' },
  { value: 'x1080x', label: 'X1080X' },
]
const TIME_OPTIONS = [
  { value: '24h', label: '24 小时' },
  { value: '7d', label: '7 天' },
  { value: 'all', label: '全部' },
]
const SORT_OPTIONS = [
  { value: 'newest', label: '最新' },
  { value: 'oldest', label: '最旧' },
]

const openChip = ref<'source' | 'time' | 'sort' | null>(null)

const sourceLabel = computed(
  () => SOURCE_OPTIONS.find((o) => o.value === wall.value.filters.source)?.label ?? '全部',
)
const timeLabel = computed(
  () => TIME_OPTIONS.find((o) => o.value === String(wall.value.filters.time))?.label ?? '全部',
)
const sortLabel = computed(
  () => SORT_OPTIONS.find((o) => o.value === String(wall.value.filters.sort))?.label ?? '最新',
)

function toggleChip(key: 'source' | 'time' | 'sort'): void {
  openChip.value = openChip.value === key ? null : key
}
function pickSource(v: string): void {
  store.setWallFilter('source', v)
  openChip.value = null
}
function pickTime(v: string): void {
  store.setWallFilter('time', v as 'all' | '24h' | '7d')
  openChip.value = null
}
function pickSort(v: string): void {
  store.setWallFilter('sort', v as 'newest' | 'oldest')
  openChip.value = null
}

// 点击外部关闭筛选器
function onDocClick(e: MouseEvent): void {
  const target = e.target as HTMLElement
  if (!target.closest('.filter-chip')) {
    openChip.value = null
  }
}

const { model: queryModel, flush: flushQuery } = useDebouncedSync(
  () => wall.value.filters.query,
  (v) => store.setWallFilter('query', v),
  300,
)

const kpiTotal = computed(() => wall.value.posters.length)
const kpiNew24h = computed(() => {
  const now = Date.now()
  return wall.value.posters.filter((p) => now - p.ts < 86_400_000).length
})
const kpiDelivered = computed(
  () => wall.value.posters.filter((p) => p.status === 'delivered').length,
)

const pageList = computed<Array<number | '…'>>(() => paginate(wall.value.page, totalPages.value))

function goto(p: number | '…'): void {
  if (p === '…') return
  store.setWallPage(p)
  if (typeof window !== 'undefined') {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
}

async function onRefresh(): Promise<void> {
  await store.loadPosters(true)
  toast.success('已刷新海报墙')
}

const settingsOpen = ref(false)
function openSettings(): void {
  settingsOpen.value = true
}
function closeSettings(): void {
  settingsOpen.value = false
}

async function onDeliver(id: Poster['id']): Promise<void> {
  const p = wall.value.posters.find((x) => String(x.id) === String(id))
  if (p) toast.info(`正在投递「${p.title.slice(0, 20)}…」`)
  const r = await store.deliverPoster(id)
  if (r.ok && r.queued) toast.success(`已加入 ${r.deliverTo || '默认'} 投递队列`)
  else toast.error(`投递失败：${r.detail ?? '任务未入队'}`)
}

async function onOpen(id: Poster['id']): Promise<void> {
  await store.openPosterDetail(id)
}

function onClose(): void {
  store.closePosterDetail()
}

const posterModalRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => wall.value.detailOpen,
  container: posterModalRef,
  onClose,
})

async function onDeliverFromModal(): Promise<void> {
  if (!wall.value.detail) return
  await onDeliver(wall.value.detail.id)
  store.closePosterDetail()
}

onMounted(() => {
  void store.loadPosters()
  document.addEventListener('click', onDocClick)
})
onBeforeUnmount(() => {
  store.dispose()
  document.removeEventListener('click', onDocClick)
})
</script>

<template>
  <div class="legacy-page-crawler">
    <CrawlerTabSeg>
      <template #actions>
        <button type="button" class="icon-btn" title="设置" aria-label="设置" @click="openSettings">
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="3" />
            <path
              d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"
            />
          </svg>
        </button>
      </template>
    </CrawlerTabSeg>
    <main class="page" id="page-wall">
      <div class="page-inner">
        <div class="page-header">
          <div class="page-header-text">
            <h1 class="page-title">海报墙</h1>
            <div class="page-meta-row">
              <span class="meta-chip"
                ><b id="wallCount">{{ kpiTotal }}</b> 条</span
              >
              <span class="meta-divider"></span>
              <span class="meta-chip"
                ><b id="wallNew24h">{{ kpiNew24h }}</b> 24h 新增</span
              >
              <span class="meta-divider"></span>
              <span class="meta-chip success"
                ><b id="wallDelivered">{{ kpiDelivered }}</b> 已投递</span
              >
            </div>
          </div>
          <div class="page-header-actions">
            <button class="btn btn-secondary" id="btnRefresh" type="button" @click="onRefresh">
              <svg
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path d="M23 4v6h-6M1 20v-6h6" />
                <path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15" />
              </svg>
              刷新
            </button>
          </div>
        </div>

        <div class="filter-bar-compact">
          <div class="filter-search">
            <svg
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              viewBox="0 0 24 24"
              aria-hidden="true"
            >
              <circle cx="11" cy="11" r="8" />
              <path d="M21 21l-4.35-4.35" />
            </svg>
            <input
              v-model="queryModel"
              id="searchInput"
              type="text"
              aria-label="搜索海报（标题或 TID）"
              placeholder="搜索标题 / TID..."
              autocomplete="off"
              spellcheck="false"
              @change="flushQuery"
              @keydown.enter.prevent="flushQuery"
            />
            <span class="kbd-hint">/</span>
          </div>

          <div
            class="filter-chip"
            data-filter="source"
            tabindex="0"
            role="button"
            :class="{ open: openChip === 'source', 'has-value': wall.filters.source !== '' }"
            @click="toggleChip('source')"
            @keydown.enter.prevent="toggleChip('source')"
            @keydown.space.prevent="toggleChip('source')"
          >
            <span data-label>来源：{{ sourceLabel }}</span>
            <svg
              class="caret"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              viewBox="0 0 24 24"
            >
              <path d="M6 9l6 6 6-6" />
            </svg>
            <div class="popover" data-popover>
              <button
                v-for="opt in SOURCE_OPTIONS"
                :key="opt.value"
                class="popover-item"
                :class="{ active: wall.filters.source === opt.value }"
                :data-value="opt.value"
                type="button"
                @click.stop="pickSource(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>

          <div
            class="filter-chip"
            data-filter="time"
            tabindex="0"
            role="button"
            :class="{ open: openChip === 'time', 'has-value': String(wall.filters.time) !== 'all' }"
            @click="toggleChip('time')"
            @keydown.enter.prevent="toggleChip('time')"
            @keydown.space.prevent="toggleChip('time')"
          >
            <span data-label>时间：{{ timeLabel }}</span>
            <svg
              class="caret"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              viewBox="0 0 24 24"
            >
              <path d="M6 9l6 6 6-6" />
            </svg>
            <div class="popover" data-popover>
              <button
                v-for="opt in TIME_OPTIONS"
                :key="opt.value"
                class="popover-item"
                :class="{ active: String(wall.filters.time) === opt.value }"
                :data-value="opt.value"
                type="button"
                @click.stop="pickTime(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>

          <div
            class="filter-chip"
            data-filter="sort"
            tabindex="0"
            role="button"
            :class="{
              open: openChip === 'sort',
              'has-value': String(wall.filters.sort) !== 'newest',
            }"
            @click="toggleChip('sort')"
            @keydown.enter.prevent="toggleChip('sort')"
            @keydown.space.prevent="toggleChip('sort')"
          >
            <span data-label>排序：{{ sortLabel }}</span>
            <svg
              class="caret"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              viewBox="0 0 24 24"
            >
              <path d="M6 9l6 6 6-6" />
            </svg>
            <div class="popover" data-popover>
              <button
                v-for="opt in SORT_OPTIONS"
                :key="opt.value"
                class="popover-item"
                :class="{ active: String(wall.filters.sort) === opt.value }"
                :data-value="opt.value"
                type="button"
                @click.stop="pickSort(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>
        </div>

        <PosterGrid v-if="filteredPosters.length > 0" @open="onOpen" @deliver="onDeliver" />

        <div v-else-if="!wall.loading" class="empty-state" id="wallEmpty">
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <circle cx="9" cy="9" r="2" />
            <path d="M21 15l-5-5L5 21" />
          </svg>
          <h3>暂无内容</h3>
          <p>{{ wall.error || '试试切换时间范围、来源，或新建一条抓取任务' }}</p>
          <router-link
            v-if="!wall.error"
            :to="{ path: '/admin/crawler/tasks', query: { new: '1' } }"
            class="btn btn-primary btn-sm"
            id="btnEmptyNewTask"
            style="margin-top: 12px"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <line x1="12" y1="5" x2="12" y2="19" />
              <line x1="5" y1="12" x2="19" y2="12" />
            </svg>
            新建抓取任务
          </router-link>
        </div>

        <div v-if="filteredPosters.length > 0 && totalPages > 1" class="pager" id="pager">
          <button
            class="pager-btn"
            type="button"
            :disabled="wall.page <= 1"
            aria-label="上一页"
            @click="goto(wall.page - 1)"
          >
            ‹
          </button>
          <template v-for="(p, i) in pageList" :key="i">
            <button
              v-if="p !== '…'"
              class="pager-btn"
              type="button"
              :class="{ active: p === wall.page }"
              @click="goto(p)"
            >
              {{ p }}
            </button>
            <span v-else class="pager-ellipsis">…</span>
          </template>
          <button
            class="pager-btn"
            type="button"
            :disabled="wall.page >= totalPages"
            aria-label="下一页"
            @click="goto(wall.page + 1)"
          >
            ›
          </button>
          <span class="pager-info">共 {{ filteredPosters.length }} 条 · {{ totalPages }} 页</span>
        </div>
      </div>
    </main>

    <CrawlerSettingsModal :open="settingsOpen" @close="closeSettings" />

    <div v-if="wall.detailOpen" class="modal-overlay open" id="posterModal" @click.self="onClose">
      <div ref="posterModalRef" class="modal modal-poster" role="dialog" aria-modal="true" tabindex="-1">
        <button class="modal-close" type="button" aria-label="关闭" @click="onClose">×</button>
        <div class="poster-modal-body">
          <div class="poster-modal-img">
            <img
              v-if="wall.detail"
              id="modalImg"
              :src="wall.detail.cover"
              :alt="wall.detail.title"
            />
          </div>
          <div class="poster-modal-info">
            <div class="poster-modal-meta">
              <span class="chip chip-accent" id="modalSource">{{ wall.detail?.source }}</span>
              <span v-if="wall.detail?.section" class="chip" id="modalSection">{{
                wall.detail.section
              }}</span>
            </div>
            <h2 class="poster-modal-title" id="modalTitle">{{ wall.detail?.title }}</h2>
            <div class="poster-modal-desc" id="modalDesc">
              <template v-if="wall.detail?.desc">{{ wall.detail.desc }}</template>
              <template v-else-if="wall.detailLoading">加载详情中…</template>
              <template v-else>暂无详情摘要</template>
            </div>
            <div class="poster-modal-tags" id="modalTags">
              <span v-for="t in wall.detail?.tags || []" :key="t" class="chip">{{ t }}</span>
            </div>
            <div class="poster-modal-info-row">
              <span class="meta-k">TID</span>
              <span class="meta-v" id="modalTid">{{ wall.detail?.tid || '—' }}</span>
            </div>
            <div class="poster-modal-info-row">
              <span class="meta-k">采集时间</span>
              <span class="meta-v" id="modalTime">{{
                wall.detail ? formatTime(wall.detail.ts) : '—'
              }}</span>
            </div>
            <div class="poster-modal-actions">
              <a
                v-if="wall.detail?.link"
                class="btn btn-secondary"
                id="modalLink"
                :href="wall.detail.link"
                target="_blank"
                rel="noopener noreferrer"
              >
                <svg
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  <path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71" />
                  <path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71" />
                </svg>
                原帖
              </a>
              <button
                v-if="wall.detail && canDeliver(wall.detail)"
                class="btn btn-primary"
                id="modalDeliver"
                type="button"
                @click="onDeliverFromModal"
              >
                <svg
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4" />
                  <path d="M7 10l5 5 5-5" />
                  <path d="M12 15V3" />
                </svg>
                {{ deliverLabel(wall.detail) }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* poster 详情弹层私有样式（从 crawler.css modals 段迁入，去 .legacy-page-crawler 前缀）。
   .modal-overlay/.modal/.modal-close|header|body|footer 容器与 @keyframes modalIn 仍由 crawler.css 全局提供（多 modal 共享）。 */
/* page-header meta-row 统计 chips 私有样式（从 crawler.css base 段迁入）。 */
.meta-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.meta-chip b {
  color: var(--text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  font-size: var(--fs-md);
}
.meta-chip.success b {
  color: var(--state-success);
}
.meta-chip.warn b {
  color: var(--state-warning);
}
.meta-chip.danger b {
  color: var(--state-error);
}
.meta-chip.muted b {
  color: var(--faint);
}
.meta-divider {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--faint);
  opacity: 0.6;
}
.modal-poster {
  max-width: 960px;
}
.poster-modal-body {
  display: grid;
  grid-template-columns: 360px 1fr;
  min-height: 480px;
}
.poster-modal-img {
  background: #000;
  overflow: hidden;
  aspect-ratio: 2 / 3;
}
.poster-modal-img img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.poster-modal-info {
  padding: 28px 28px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
  position: relative;
}
.poster-modal-meta {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.poster-modal-title {
  font-size: 22px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--text);
}
.poster-modal-desc {
  font-size: var(--fs-md);
  color: var(--muted);
  line-height: 1.7;
}
.poster-modal-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.poster-modal-info-row {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-top: 1px solid var(--border);
  font-size: var(--fs-base);
}
.meta-k {
  color: var(--muted);
}
.meta-v {
  color: var(--text);
  font-family: 'SF Mono', ui-monospace, monospace;
  font-variant-numeric: tabular-nums;
}
.poster-modal-actions {
  margin-top: auto;
  padding-top: 16px;
  padding-bottom: 4px;
  display: flex;
  gap: 10px;
  position: sticky;
  bottom: 0;
  background: linear-gradient(to top, var(--glass-bg-strong) 70%, transparent);
}
.poster-modal-actions .btn {
  flex: 1;
}
@media (max-width: 720px) {
  .poster-modal-body {
    grid-template-columns: 1fr;
  }
  .poster-modal-img {
    aspect-ratio: 3/4;
  }
}
/* filter-bar-compact 紧凑过滤条 + pager-btn 分页按钮私有样式（从 crawler.css forms/responsive 段迁入）。
   .filter-search 输入框 / .pager|.pager-info 容器基样仍由 crawler.css 全局提供（多组件共享），
   本块内 .filter-bar-compact .filter-search responsive 覆盖经 scoped data-v 提特异性胜出。 */
.filter-bar-compact {
  position: relative;
  z-index: var(--z-filter-bar);
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 22px;
  flex-wrap: wrap;
}
.pager-btn {
  position: relative;
  min-width: 36px;
  height: 36px;
  padding: 0 10px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-base);
  transition: all var(--motion-fast) var(--easing);
}
.pager-btn::after {
  content: '';
  position: absolute;
  inset: -6px;
}
.pager-btn:hover:not(:disabled):not(.active) {
  background: rgba(255, 255, 255, 0.08);
  border-color: var(--border-strong);
}
.pager-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.pager-btn.active {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  border-color: transparent;
  color: var(--text-on-accent);
  font-weight: 600;
}
.pager-ellipsis {
  color: var(--muted);
  padding: 0 4px;
}
@media (min-width: 768px) and (max-width: 1024px) {
  .filter-bar-compact {
    flex-wrap: wrap;
  }
  .filter-bar-compact .filter-search {
    flex-basis: 100%;
    min-width: 0;
  }
}
@media (max-width: 768px) {
  .filter-bar-compact {
    gap: 8px;
  }
}
</style>
