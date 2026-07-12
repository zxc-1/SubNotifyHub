<script setup lang="ts">
// features/dedup/components/FilterBar.vue —— 重复组列表的筛选/排序/密度条 + 扫描 CTA

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import FilterChip from '@/components/FilterChip.vue'
import Icon from '@/components/Icon.vue'
import { useDebouncedRef } from '@/composables/useDebounce'
import { useDedupStore } from '../store'
import { formatBytes, formatNumber, isTerminalScan } from '../utils'
import type { ScanTarget, ScanStatus } from '../api'
import { useToast } from '@/composables/useToast'
import RuleTemplatesModal from './RuleTemplatesModal.vue'

const store = useDedupStore()
const pathFilterInput = ref(String(store.groups.filters.path_filter ?? ''))
const debouncedPathFilter = useDebouncedRef(pathFilterInput.value, 300)
let lastAppliedPathFilter = pathFilterInput.value

const MEDIA_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'movie', label: '电影' },
  { value: 'series', label: '剧集' },
  { value: 'adult', label: '成人' },
]

const MATCH_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'exact', label: '完全相同 (sha1)' },
  { value: 'media_id', label: '同一作品' },
  { value: 'similarity', label: '相似度' },
]

const SORT_OPTIONS = [
  { value: 'reclaimable_size:desc', label: '可释空间 ↓' },
  { value: 'reclaimable_size:asc', label: '可释空间 ↑' },
  { value: 'total_size:desc', label: '总大小 ↓' },
  { value: 'file_count:desc', label: '文件数 ↓' },
  { value: 'score_diff:desc', label: '评分差 ↓' },
]

const DENSITY_OPTIONS = [
  { value: 'card', label: '卡片' },
  { value: 'compact', label: '紧凑' },
]

const mediaType = computed({
  get: () => String(store.groups.filters.media_type ?? ''),
  set: (v: string) => store.setGroupsFilter('media_type', v as '' | 'movie' | 'series' | 'adult'),
})
const matchType = computed({
  get: () => String(store.groups.filters.match_type ?? ''),
  set: (v: string) =>
    store.setGroupsFilter('match_type', v as '' | 'exact' | 'media_id' | 'similarity'),
})
const sort = computed({
  get: () => store.groups.sort,
  set: (v: string) => store.setGroupsSort(v),
})
const density = computed({
  get: () => store.groups.density,
  set: (v: string) => {
    store.groups.density = v as 'card' | 'compact'
  },
})

function flushPathFilter(): void {
  applyPathFilter(pathFilterInput.value)
}

function applyPathFilter(value: string): void {
  if (value === lastAppliedPathFilter) return
  lastAppliedPathFilter = value
  store.setGroupsFilter('path_filter', value)
}

watch(pathFilterInput, (value) => {
  debouncedPathFilter.value = value
})
watch(debouncedPathFilter, applyPathFilter)

// —— 扫描 CTA（从 MediaHero 搬来，归属于重复清理页）——
const toast = useToast()
const scan = computed(() => store.scan)

const TARGETS: Array<{ id: ScanTarget; label: string }> = [
  { id: '115', label: '115 网盘' },
  { id: 'emby', label: 'Emby 媒体库' },
  { id: 'all', label: '全部 (115 + Emby)' },
]

// 扫描进行中：非空闲且非终态。用于禁用 CTA，避免重复点击并发起两个任务扫同一库。
const scanning = computed(() => {
  const s = scan.value
  if (!s) return false
  const status = String(s.status ?? '').toLowerCase()
  if (status === 'idle' || status === '') return false
  return !isTerminalScan(s as unknown as ScanStatus)
})

const ctaLabel = computed(() => {
  if (scanning.value) return '扫描进行中…'
  const t = TARGETS.find((x) => x.id === scan.value?.target)
  return `开始扫描 · ${t ? t.label : '全部'}`
})

const popoverOpen = ref(false)
const ctaRef = ref<HTMLElement | null>(null)
const rulesModalOpen = ref(false)

function togglePopover(e: MouseEvent): void {
  e.stopPropagation()
  popoverOpen.value = !popoverOpen.value
}

async function startScan(target: ScanTarget): Promise<void> {
  // 前置守卫：扫描进行中直接忽略，避免重复点击并发起两个任务扫同一库（后端也有并发闸兜底）。
  if (scanning.value) {
    toast.info('扫描进行中，请等待当前任务完成')
    return
  }
  if (scan.value) scan.value.target = target
  popoverOpen.value = false
  try {
    await store.startScan(target)
    toast.success('扫描已启动')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '扫描启动失败')
  }
}

function onDocClick(e: MouseEvent): void {
  if (!popoverOpen.value) return
  if (ctaRef.value && ctaRef.value.contains(e.target as Node)) return
  popoverOpen.value = false
}

onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))
</script>

<template>
  <div class="dedup-filter-bar" id="filterBar">
    <!-- 第一行：当前状态（KPI）+ 主操作（规则 / 扫描 CTA） -->
    <div class="filter-row filter-row-top">
      <span class="dedup-filter-meta" id="filterCount">
        <Icon name="layers" :size="14" />
        <b>{{ formatNumber(store.kpi.groups) }}</b> 组 ·
        <b>{{ formatNumber(store.kpi.files) }}</b> 文件 ·
        <b>{{ formatBytes(store.kpi.reclaimable) }}</b> 可释
      </span>

      <div class="filter-row-actions">
        <!-- 规则模板：打开弹窗管理去重判定规则 -->
        <button
          type="button"
          class="btn btn-secondary btn-sm dedup-rules-btn"
          data-act="open-rules"
          @click="rulesModalOpen = true"
        >
          <Icon name="layers" :size="14" />
          <span>规则</span>
        </button>

        <!-- 扫描 CTA：归属于重复清理工具栏 -->
        <div ref="ctaRef" class="hero-cta" :class="{ open: popoverOpen }">
      <button
        type="button"
        class="btn btn-primary scan-btn"
        :disabled="scanning"
        @click="startScan(scan?.target ?? 'all')"
      >
        <svg
          width="16" height="16" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"
          aria-hidden="true"
        >
          <circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" />
        </svg>
        <span>{{ ctaLabel }}</span>
      </button>
      <button
        type="button"
        class="hero-cta-split"
        aria-label="选择扫描目标"
        :disabled="scanning"
        @click="togglePopover"
      >
        <svg
          viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
          stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
        >
          <polyline points="6 9 12 15 18 9" />
        </svg>
      </button>
          <div class="popover" role="menu">
            <button
              v-for="t in TARGETS"
              :key="t.id"
              type="button"
              class="hero-cta-target-row"
              :data-target="t.id"
              :disabled="scanning"
              @click="startScan(t.id)"
            >
              <span class="hero-cta-target-label">{{ t.label }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 第二行：搜索（撑满）+ 筛选 chip -->
    <div class="filter-row filter-row-bottom">
      <div class="filter-search">
        <Icon name="search" :size="16" />
        <input
          v-model="pathFilterInput"
          type="text"
          placeholder="按路径筛选"
          aria-label="按路径筛选重复组"
          autocomplete="off"
          spellcheck="false"
          @change="flushPathFilter"
          @keydown.enter.prevent="flushPathFilter"
        />
      </div>
      <div class="filter-chip-host" id="chipHost">
        <FilterChip v-model="mediaType" label="媒体类型" :options="MEDIA_OPTIONS" />
        <FilterChip v-model="matchType" label="匹配方式" :options="MATCH_OPTIONS" />
        <FilterChip v-model="sort" label="排序" :options="SORT_OPTIONS" />
        <FilterChip v-model="density" label="密度" :options="DENSITY_OPTIONS" />
      </div>
    </div>

    <RuleTemplatesModal :open="rulesModalOpen" @close="rulesModalOpen = false" />
  </div>
</template>

<style scoped>
/* 重复组筛选条私有样式（原 dedup.css duplicates 段 .dedup-filter-* 迁入，去 .legacy-page-dedup 前缀）。
   .form-input 为共享原子、FilterChip 自带样式，留全局。 */
.dedup-filter-bar {
  position: sticky;
  top: 88px;
  z-index: var(--z-filter-bar);
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 18px;
}
/* 两行分组：第一行状态+主操作，第二行搜索+筛选 */
.filter-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
/* 第一行：KPI 靠左、操作靠右 */
.filter-row-top {
  justify-content: space-between;
}
.filter-row-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
}
.dedup-filter-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-base);
  color: var(--muted);
}
.dedup-filter-meta b {
  color: var(--text);
  font-weight: 600;
}

/* 搜索胶囊：镜像 crawler .filter-search，flex:1 撑满整行 */
.filter-search {
  flex: 1;
  min-width: 260px;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 42px;
  padding: 0 12px 0 14px;
  background: var(--glass-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  transition: border-color var(--motion-fast) var(--easing);
}
.filter-search:focus-within {
  border-color: var(--accent);
}
.filter-search :deep(svg) {
  width: 16px;
  height: 16px;
  color: var(--muted);
  flex-shrink: 0;
}
.filter-search input {
  flex: 1;
  height: 100%;
  background: transparent;
  border: none;
  outline: none;
  color: var(--text);
  font-size: var(--fs-md);
}
.filter-search input::placeholder {
  color: var(--faint);
}

/* chip 组：拉成 42px 胶囊，对齐 crawler 视觉（FilterChip 为共享组件，用 :deep 穿透 scoped） */
.filter-chip-host {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.filter-chip-host :deep(.chip-btn) {
  height: 42px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  background: var(--glass-bg);
  font-size: var(--fs-base);
}
.filter-chip-host :deep(.chip-btn:hover),
.filter-chip-host :deep(.is-open .chip-btn) {
  border-color: color-mix(in srgb, var(--accent) 40%, transparent);
  background: var(--glass-bg);
}
.filter-chip-host :deep(.has-value .chip-btn) {
  border-color: var(--accent);
  color: var(--accent-text);
}

/* —— 扫描 CTA（从旧 MediaHero scoped 迁入）—— */
.hero-cta {
  position: relative;
  display: inline-flex;
  align-items: stretch;
}
.hero-cta .scan-btn {
  min-height: 42px;
  padding-right: 14px;
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
/* 规则按钮抬到 42px，与搜索/chip/扫描 CTA 一行看齐 */
.dedup-rules-btn {
  min-height: 42px;
}
.hero-cta-split {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 42px;
  width: 38px;
  border: none;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: var(--text-on-accent);
  border-top-right-radius: var(--radius-sm);
  border-bottom-right-radius: var(--radius-sm);
  box-shadow: 0 4px 12px var(--accent-glow);
  cursor: pointer;
  transition: filter var(--motion-fast) var(--easing);
}
.hero-cta-split::before {
  content: '';
  position: absolute;
  left: 0;
  top: 8px;
  bottom: 8px;
  width: 1px;
  background: rgba(255, 255, 255, 0.25);
}
.hero-cta-split:hover {
  filter: brightness(1.06);
}
.hero-cta-split svg {
  width: 14px;
  height: 14px;
}
.hero-cta .popover {
  display: none;
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  left: auto;
  min-width: 220px;
  z-index: var(--z-popover, 200);
  background: var(--surface-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-lg);
  padding: 6px;
  flex-direction: column;
  gap: 2px;
}
.hero-cta.open .popover {
  display: flex;
}
.hero-cta-target-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border: none;
  background: transparent;
  border-radius: 8px;
  cursor: pointer;
  color: var(--muted);
  font-size: var(--fs-md);
  transition: all var(--motion-fast) var(--easing);
}
.hero-cta-target-row:hover {
  background: color-mix(in srgb, var(--accent) 10%, transparent);
  color: var(--text);
}
</style>
