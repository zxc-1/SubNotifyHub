<script setup lang="ts">
// features/dedup/components/FilterBar.vue —— 重复组列表工具条：路径筛选 + 类型 / 匹配方式 / 排序 + 卡片 / 紧凑视图
// 透明行，不套框；只有偏离默认值的筛选才点亮（排序这类永远有值的不点亮）。扫描与规则在页头（ScanActions）。
import { computed, ref, watch } from 'vue'
import FilterChip from '@/components/FilterChip.vue'
import Icon from '@/components/Icon.vue'
import { useDebouncedRef } from '@/composables/useDebounce'
import { useDedupStore } from '../store'

const store = useDedupStore()
const pathFilterInput = ref(String(store.groups.filters.path_filter ?? ''))
const debouncedPathFilter = useDebouncedRef(pathFilterInput.value, 300)
let lastAppliedPathFilter = pathFilterInput.value

const DEFAULT_SORT = 'reclaimable_size:desc'
const MEDIA_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'movie', label: '电影' },
  { value: 'series', label: '剧集' },
  { value: 'adult', label: '成人' },
]
const MATCH_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'exact', label: '文件完全相同' },
  { value: 'media_id', label: '同一作品' },
  { value: 'similarity', label: '名称相似' },
]
const SORT_OPTIONS = [
  { value: 'reclaimable_size:desc', label: '可释放空间从大到小' },
  { value: 'reclaimable_size:asc', label: '可释放空间从小到大' },
  { value: 'total_size:desc', label: '总大小从大到小' },
  { value: 'file_count:desc', label: '版本数从多到少' },
  { value: 'score_diff:desc', label: '质量分差从大到小' },
]

const mediaType = computed({
  get: () => String(store.groups.filters.media_type ?? ''),
  set: (v: string) => store.setGroupsFilter('media_type', v as '' | 'movie' | 'series' | 'adult'),
})
const matchType = computed({
  get: () => String(store.groups.filters.match_type ?? ''),
  set: (v: string) => store.setGroupsFilter('match_type', v as '' | 'exact' | 'media_id' | 'similarity'),
})
const sort = computed({
  get: () => store.groups.sort,
  set: (v: string) => store.setGroupsSort(v),
})

function applyPathFilter(value: string): void {
  if (value === lastAppliedPathFilter) return
  lastAppliedPathFilter = value
  store.setGroupsFilter('path_filter', value)
}
function flushPathFilter(): void {
  applyPathFilter(pathFilterInput.value)
}
watch(pathFilterInput, (value) => {
  debouncedPathFilter.value = value
})
watch(debouncedPathFilter, applyPathFilter)
</script>

<template>
  <div id="filterBar" class="m-toolbar dedup-toolbar">
    <label class="m-search">
      <Icon name="search" :size="15" />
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
    </label>
    <FilterChip v-model="mediaType" label="类型" :options="MEDIA_OPTIONS" />
    <FilterChip v-model="matchType" label="匹配方式" :options="MATCH_OPTIONS" />
    <span class="m-spacer" />
    <FilterChip v-model="sort" label="排序" :options="SORT_OPTIONS" :default-value="DEFAULT_SORT" />
    <div class="m-seg is-sm view-toggle" role="group" aria-label="列表视图">
      <button
        type="button"
        :class="{ 'is-active': store.groups.density === 'card' }"
        :aria-pressed="store.groups.density === 'card'"
        title="卡片（逐个版本对比）"
        @click="store.groups.density = 'card'"
      >
        卡片
      </button>
      <button
        type="button"
        :class="{ 'is-active': store.groups.density === 'compact' }"
        :aria-pressed="store.groups.density === 'compact'"
        title="紧凑列表"
        @click="store.groups.density = 'compact'"
      >
        紧凑
      </button>
    </div>
  </div>
</template>

<style scoped>
@media (max-width: 768px) {
  .dedup-toolbar {
    flex-wrap: nowrap;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .dedup-toolbar::-webkit-scrollbar {
    display: none;
  }
  .dedup-toolbar .m-search {
    flex: 0 0 180px;
  }
  .dedup-toolbar .m-spacer {
    display: none;
  }
}
</style>
