<script setup lang="ts">
// features/dedup/DuplicatesPage.vue —— 重复清理
// 骨架：模块 tab（兼标题）+ 主操作 → 统计行 → 扫描进度（仅扫描中）→ 工具条 → 两列组卡片 → 详情抽屉。
// 统计行用后端全量快照统计（与筛选 / 分页无关），每个数字只出现一次。
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import AsyncState from '@/components/AsyncState.vue'
import MediaShell from '@/features/media/components/MediaShell.vue'
import ScanActions from './components/ScanActions.vue'
import ScanProgress from './components/ScanProgress.vue'
import FilterBar from './components/FilterBar.vue'
import GroupGrid from './components/GroupGrid.vue'
import GroupDrawer from './components/GroupDrawer.vue'
import { useDedupStore } from './store'
import { formatBytes, formatNumber, relativeTime } from './utils'

// RuleTemplatesModal（feature="dedup"）的弹窗内容仍用 legacy 原子样式
import '@/styles/shared-base.css'
import './dedup.css'

const store = useDedupStore()
const { groups, kpi, snapshotScan } = storeToRefs(store)

const reclaim = computed(() => {
  if (kpi.value.reclaimable == null) return { value: '—', unit: '' }
  const [value, unit] = formatBytes(kpi.value.reclaimable).split(' ')
  return { value, unit: unit ?? '' }
})
const typeCount = (...keys: string[]) => keys.reduce((n, k) => n + Number(kpi.value.byMediaType[k] ?? 0), 0)
const movies = computed(() => typeCount('movie'))
// 后端库里是 tv，前端筛选项叫 series，两个都认
const series = computed(() => typeCount('tv', 'series'))
const adult = computed(() => typeCount('adult'))

const SCOPE_LABEL: Record<string, string> = { all: '115 + Emby', '115': '115 网盘', emby: 'Emby' }
const scopeLabel = computed(() => (snapshotScan.value ? (SCOPE_LABEL[snapshotScan.value.target] ?? snapshotScan.value.target) : ''))

onMounted(() => {
  void store.loadGroups()
  void store.refreshActiveScan()
})
onBeforeUnmount(() => {
  store.stopScanPolling()
})
</script>

<template>
  <main class="m-page dedup-duplicates">
    <div class="m-page-inner">
      <MediaShell>
        <template #actions>
          <ScanActions />
        </template>
        <template #stats>
          <div class="m-stats" aria-label="重复清理统计">
            <div class="m-stat is-hero">
              <b class="m-stat-value m-num">{{ reclaim.value }}<small v-if="reclaim.unit">{{ reclaim.unit }}</small></b>
              <span class="m-stat-label">可释放空间</span>
            </div>
            <div class="m-stat">
              <b class="m-stat-value m-num">{{ formatNumber(kpi.groups) }}</b>
              <span class="m-stat-label">重复组</span>
            </div>
            <div class="m-stat">
              <b class="m-stat-value m-num">{{ kpi.files == null ? '—' : formatNumber(kpi.files) }}</b>
              <span class="m-stat-label">涉及文件</span>
            </div>
            <div v-if="movies || series" class="m-stat">
              <b class="m-stat-value m-num">{{ formatNumber(movies) }}<small>/ {{ formatNumber(series) }}</small></b>
              <span class="m-stat-label">电影 / 剧集</span>
            </div>
            <div v-if="adult" class="m-stat">
              <b class="m-stat-value m-num">{{ formatNumber(adult) }}</b>
              <span class="m-stat-label">成人</span>
            </div>
            <p v-if="snapshotScan" class="m-stats-meta">
              上次扫描 <b>{{ relativeTime(snapshotScan.at) }}</b><br />范围 <b>{{ scopeLabel }}</b>
            </p>
          </div>
        </template>
      </MediaShell>

      <ScanProgress />
      <FilterBar />

      <AsyncState
        :loading="groups.loading && !groups.items.length"
        :error="groups.error"
        loading-message="加载重复组…"
        :retry="() => store.loadGroups()"
      >
        <GroupGrid />
      </AsyncState>
    </div>

    <GroupDrawer />
  </main>
</template>

<style scoped>
/* 主数字的单位跟随正文色：渐变字（background-clip:text）会把子元素一起变透明 */
.m-stat.is-hero .m-stat-value small {
  -webkit-text-fill-color: var(--m-text-2);
  color: var(--m-text-2);
}
</style>
