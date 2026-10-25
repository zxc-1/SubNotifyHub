<script setup lang="ts">
// features/rapid/RapidTasksPage.vue —— 秒传任务监控主页
// 复用 dedup 页面外壳（.legacy-page-dedup + MediaNav 统一导航）+ 自有列表/筛选/抽屉。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useRapidStore } from './store'
import {
  RAPID_CARD_GAP,
  RAPID_CARD_HEIGHT,
  RAPID_CARD_HEIGHT_NARROW,
  RAPID_CARD_NARROW_QUERY,
  isRunningTask,
} from './utils'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useVirtualList } from '@/composables/useVirtualList'
import AsyncState from '@/components/AsyncState.vue'

import RapidToolbar from './components/RapidToolbar.vue'
import RapidTaskCard from './components/RapidTaskCard.vue'
import RapidTaskDetail from './components/RapidTaskDetail.vue'
import RapidShareSelection from './components/RapidShareSelection.vue'
import MediaNav from '../dedup/components/MediaNav.vue'

import '@/styles/shared-base.css'
// 秒传页复用媒体管理页的容器体系（.legacy-page-dedup / .dedup-page / .dedup-inner），
// 这些规则住在 dedup.css，须显式 import；否则仅在先访问过 dedup 页时靠残留样式生效。
import '../dedup/dedup.css'
import './rapid.css'

const store = useRapidStore()
const toast = useToast()
const { confirm } = useConfirm()
const { list, visibleItems } = storeToRefs(store)
const deletingTaskIds = ref(new Set<string>())

// 窄屏卡片会换行变高（rapid.css 同一断点下 --rapid-card-h 变大），虚拟行高必须跟着变，
// 否则每行都按桌面高度定位，累积偏移会让卡片和滚动位置错开。
const isNarrow = ref(false)
let narrowMql: MediaQueryList | null = null
function syncNarrow(): void {
  isNarrow.value = !!narrowMql?.matches
}
const cardHeight = computed(() => (isNarrow.value ? RAPID_CARD_HEIGHT_NARROW : RAPID_CARD_HEIGHT))

const {
  containerRef: virtualTaskContainerRef,
  containerStyle: virtualTaskContainerStyle,
  wrapperStyle: virtualTaskWrapperStyle,
  visibleItems: virtualTaskItems,
} = useVirtualList({
  items: visibleItems,
  // 卡片高度是固定值，与 RapidTaskCard 的 --rapid-card-h 同源；
  // 两边一旦漂移，虚拟行的 padding 位移就会和真实卡片错位。
  itemHeight: cardHeight,
  itemGap: RAPID_CARD_GAP,
  overscan: 4,
})

const counts = computed(() => {
  const all = list.value.items.length
  const running = list.value.items.filter((t) => isRunningTask(String(t.status))).length
  const failed = list.value.items.filter((t) => t.status === 'failed').length
  const success = list.value.items.filter(
    (t) => t.status === 'success' || t.status === 'cleaned',
  ).length
  // 等待确认是唯一需要用户动手的状态，hero 单独提出来；它同时也计入 running。
  const waiting = list.value.items.filter((t) => t.status === 'awaiting_confirmation').length
  return { all, running, waiting, failed, success }
})

// 最近一次任务状态变更时间：给 hero 一个「系统还在动」的时间锚点。
const latestUpdatedAt = computed(() => {
  let newest = 0
  for (const t of list.value.items) {
    const ms = Date.parse(String(t.updated_at ?? ''))
    if (Number.isFinite(ms) && ms > newest) newest = ms
  }
  return newest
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

async function onDelete(taskId: string): Promise<void> {
  const ok = await confirm({
    title: '删除失败记录？',
    message: '只删除本地失败记录，不会删除网盘文件',
    okText: '删除记录',
    danger: true,
  })
  if (!ok) return
  deletingTaskIds.value.add(taskId)
  try {
    await store.deleteTask(taskId)
    toast.success('已删除失败记录')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除失败')
  } finally {
    deletingTaskIds.value.delete(taskId)
  }
}

onMounted(() => {
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    narrowMql = window.matchMedia(RAPID_CARD_NARROW_QUERY)
    syncNarrow()
    narrowMql.addEventListener('change', syncNarrow)
  }
  void store.loadTasks()
})
onBeforeUnmount(() => {
  narrowMql?.removeEventListener('change', syncNarrow)
  narrowMql = null
  store.dispose()
})
</script>

<template>
  <div class="legacy-page legacy-page-dedup">
    <main class="dedup-page">
      <div class="dedup-inner">
        <div class="page-head">
          <MediaNav />
        </div>
        <section id="page-rapid" class="dedup-tab-panel" role="tabpanel">
          <RapidToolbar
            :counts="counts"
            :active="list.filter"
            :latest-at="latestUpdatedAt"
            @change="store.setFilter"
          />

          <RapidShareSelection @submitted="store.loadTasks()" />

          <AsyncState
            :loading="list.loading && !list.loaded"
            :error="list.error"
            :empty="!visibleItems.length"
            loading-message="加载任务列表…"
            empty-title="暂无任务"
            empty-description="通过 TG 机器人或分享链接提交秒传后，任务会出现在这里。"
            :retry="() => store.loadTasks()"
          >
            <div
              ref="virtualTaskContainerRef"
              class="rapid-task-list rapid-task-list-virtual"
              :style="virtualTaskContainerStyle"
            >
              <div class="rapid-task-list-virtual-inner" :style="virtualTaskWrapperStyle">
                <RapidTaskCard
                  v-for="{ index, data: t } in virtualTaskItems"
                  :key="t.task_id"
                  :task="t"
                  :media="store.media[t.task_id] ?? null"
                  :busy="deletingTaskIds.has(t.task_id)"
                  :data-index="index"
                  @open="store.openTask"
                  @retry="onRetry"
                  @cancel="onCancel"
                  @delete="onDelete"
                />
              </div>
            </div>
          </AsyncState>
        </section>
      </div>
    </main>

    <RapidTaskDetail />
  </div>
</template>
