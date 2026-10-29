<script setup lang="ts">
// features/dedup/components/GroupGrid.vue —— 重复组卡片网格（两列；紧凑模式单列）+ 空态 + 分页
// 服务端分页，一页 24 组，不做虚拟列表。卡片样式见 GroupCard.vue。
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import EmptyState from '@/components/EmptyState.vue'
import { useDedupStore } from '../store'
import { formatNumber } from '../utils'
import { mediaKeyOf } from '../groupView'
import GroupCard from './GroupCard.vue'

const store = useDedupStore()
const { groups, media } = storeToRefs(store)

const totalPages = computed(() => Math.max(1, Math.ceil(groups.value.total / Math.max(1, groups.value.page_size))))
const filtered = computed(() => {
  const f = groups.value.filters
  return !!(f.media_type || f.match_type || f.path_filter)
})

function onOpen(groupId: string): void {
  void store.openGroup(groupId)
}
function clearFilters(): void {
  store.groups.filters.media_type = ''
  store.groups.filters.match_type = ''
  store.setGroupsFilter('path_filter', '')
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
    id="groupGridRoot"
    class="dedup-grid"
    :class="{ 'is-compact': groups.density === 'compact', 'is-loading': groups.loading }"
    :aria-busy="groups.loading"
  >
    <EmptyState
      v-if="!groups.items.length && !groups.loading && filtered"
      class="dedup-grid-empty"
      title="没有符合筛选条件的重复组"
      description="换个筛选条件，或清空筛选看全部"
    >
      <button type="button" class="m-btn m-btn-glass m-btn-sm" @click="clearFilters">清空筛选</button>
    </EmptyState>
    <EmptyState
      v-else-if="!groups.items.length && !groups.loading"
      class="dedup-grid-empty"
      title="没有发现重复"
      description="试试扩大扫描范围，或在右上角重新扫描"
    />
    <template v-else>
      <GroupCard
        v-for="g in groups.items"
        :key="g.group_id"
        :group="g"
        :media="media[mediaKeyOf(g)]"
        :compact="groups.density === 'compact'"
        @open="onOpen"
      />
    </template>
  </div>

  <nav v-if="groups.total > groups.page_size" id="groupGridPager" class="dedup-pager" aria-label="重复组分页">
    <button type="button" class="m-btn m-btn-glass m-btn-sm" :disabled="groups.page <= 1" @click="prev">上一页</button>
    <span class="dedup-pager-info m-num">{{ groups.page }} / {{ totalPages }} · 共 {{ formatNumber(groups.total) }} 组</span>
    <button type="button" class="m-btn m-btn-glass m-btn-sm" :disabled="groups.page >= totalPages" @click="next">
      下一页
    </button>
  </nav>
  <p v-else-if="groups.total > 0" id="groupGridPager" class="dedup-pager-end">共 {{ formatNumber(groups.total) }} 组</p>
</template>

<style scoped>
.dedup-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  transition: opacity var(--motion) var(--easing);
}
.dedup-grid.is-compact {
  grid-template-columns: minmax(0, 1fr);
  gap: 8px;
}
/* 重新加载时保持旧数据可见，只降低不透明度提示正在刷新 */
.dedup-grid.is-loading {
  opacity: 0.55;
}
.dedup-grid-empty {
  grid-column: 1 / -1;
}
.dedup-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-top: 22px;
}
.dedup-pager-info,
.dedup-pager-end {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.dedup-pager-end {
  margin-top: 22px;
  text-align: center;
}
@media (max-width: 1024px) {
  .dedup-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
