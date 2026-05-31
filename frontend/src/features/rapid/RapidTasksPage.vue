<script setup lang="ts">
// features/rapid/RapidTasksPage.vue —— 秒传任务监控主页
// 复用 dedup 页面外壳（.legacy-page-dedup + MediaHero + DedupTabSeg）+ 自有列表/筛选/抽屉。

import { computed, onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useRapidStore } from './store'
import { useToast } from '@/composables/useToast'
import { useVirtualList } from '@/composables/useVirtualList'
import LoadingCard from '@/components/LoadingCard.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'

import RapidStatusTabs from './components/RapidStatusTabs.vue'
import RapidTaskCard from './components/RapidTaskCard.vue'
import RapidTaskDetail from './components/RapidTaskDetail.vue'
import DedupTabSeg from '../dedup/components/DedupTabSeg.vue'
import MediaHero from '../dedup/components/MediaHero.vue'

import '@/styles/shared-base.css'
import './drawer.css'
import './rapid.css'

const store = useRapidStore()
const toast = useToast()
const { list, visibleItems } = storeToRefs(store)
const {
  containerRef: virtualTaskContainerRef,
  containerStyle: virtualTaskContainerStyle,
  wrapperStyle: virtualTaskWrapperStyle,
  visibleItems: virtualTaskItems,
} = useVirtualList({
  items: visibleItems,
  itemHeight: 172,
  itemGap: 12,
  containerHeight: 720,
  overscan: 4,
})

const counts = computed(() => {
  const all = list.value.items.length
  const running = list.value.items.filter((t) => {
    const s = String(t.status)
    return s === 'pending' || s === 'detecting' || s === 'probing_native' || s === 'receiving' ||
           s === 'resolving_openlist' || s === 'preflighting' || s === 'hashing' ||
           s === 'rapiding' || s === 'uploading' || s === 'cancel_requested' || s === 'cleaning'
  }).length
  const failed = list.value.items.filter((t) => t.status === 'failed').length
  const success = list.value.items.filter((t) => t.status === 'success' || t.status === 'cleaned').length
  return { all, running, failed, success }
})

async function onRetry(taskId: string): Promise<void> {
  try {
    await store.retryTask(taskId)
    toast.success('已重新发起任务')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重试失败')
  }
}

async function onCancel(taskId: string): Promise<void> {
  try {
    await store.cancelTask(taskId)
    toast.success('已请求取消')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '取消失败')
  }
}

onMounted(() => {
  void store.loadTasks()
})
onBeforeUnmount(() => {
  store.dispose()
})
</script>

<template>
  <div class="legacy-page legacy-page-dedup">
    <MediaHero />
    <DedupTabSeg />

    <main class="dedup-page">
      <div class="dedup-inner">
        <section id="page-rapid" class="dedup-tab-panel" role="tabpanel">
          <div class="rapid-header">
            <h2 class="rapid-title">秒传任务</h2>
            <router-link to="/admin/config" class="btn btn-ghost btn-sm">
              <Icon name="settings" :size="14" />
              去配置
            </router-link>
          </div>

          <RapidStatusTabs :active="list.filter" :counts="counts" @change="store.setFilter" />

          <ErrorCard v-if="list.error" :message="list.error" :retry="() => store.loadTasks()" />
          <LoadingCard v-else-if="list.loading && !list.loaded" message="加载任务列表…" />
          <div v-else-if="!visibleItems.length" class="empty-state">
            <p>暂无任务</p>
          </div>
          <div
            v-else
            ref="virtualTaskContainerRef"
            class="rapid-task-list rapid-task-list-virtual"
            :style="virtualTaskContainerStyle"
          >
            <div class="rapid-task-list-virtual-inner" :style="virtualTaskWrapperStyle">
              <RapidTaskCard
                v-for="{ index, data: t } in virtualTaskItems"
                :key="t.task_id"
                :task="t"
                :data-index="index"
                @open="store.openTask"
                @retry="onRetry"
                @cancel="onCancel"
              />
            </div>
          </div>
        </section>
      </div>
    </main>

    <RapidTaskDetail />
  </div>
</template>
