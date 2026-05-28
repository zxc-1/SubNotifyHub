<script setup lang="ts">
// features/dedup/components/FilterBar.vue —— 重复组列表的筛选/排序/密度条
// 旧版蓝本：static/admin_dedup/src/pages/duplicates/filterBar.js

import { computed } from 'vue'
import FilterChip from '@/components/FilterChip.vue'
import Icon from '@/components/Icon.vue'
import { useDedupStore } from '../store'
import { formatBytes, formatNumber } from '../utils'

const store = useDedupStore()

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
  set: (v: string) => store.setGroupsFilter('match_type', v as '' | 'exact' | 'media_id' | 'similarity'),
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
</script>

<template>
  <div class="dedup-filter-bar" id="filterBar">
    <span class="dedup-filter-meta" id="filterCount">
      <Icon name="layers" :size="14" />
      <b>{{ formatNumber(store.kpi.groups) }}</b> 组 ·
      <b>{{ formatNumber(store.kpi.files) }}</b> 文件 ·
      <b>{{ formatBytes(store.kpi.reclaimable) }}</b> 可释
    </span>
    <div class="dedup-filter-spacer" />
    <div class="filter-chip-host" id="chipHost">
      <FilterChip v-model="mediaType" label="媒体类型" :options="MEDIA_OPTIONS" />
      <FilterChip v-model="matchType" label="匹配方式" :options="MATCH_OPTIONS" />
      <FilterChip v-model="sort" label="排序" :options="SORT_OPTIONS" />
      <FilterChip v-model="density" label="密度" :options="DENSITY_OPTIONS" />
    </div>
  </div>
</template>
