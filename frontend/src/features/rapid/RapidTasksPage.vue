<script setup lang="ts">
// features/rapid/RapidTasksPage.vue —— 秒传任务监控主页
// 复用 dedup 页面外壳（.legacy-page-dedup + MediaNav 统一导航）+ 自有列表/筛选/抽屉。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useRapidStore } from './store'
import { useToast } from '@/composables/useToast'
import { useVirtualList } from '@/composables/useVirtualList'
import AsyncState from '@/components/AsyncState.vue'
import Icon from '@/components/Icon.vue'

import RapidStatusTabs from './components/RapidStatusTabs.vue'
import RapidTaskCard from './components/RapidTaskCard.vue'
import RapidTaskDetail from './components/RapidTaskDetail.vue'
import RapidCreateTaskModal from './components/RapidCreateTaskModal.vue'
import MediaNav from '../dedup/components/MediaNav.vue'

import '@/styles/shared-base.css'
// 秒传页复用媒体管理页的容器体系（.legacy-page-dedup / .dedup-page / .dedup-inner），
// 这些规则住在 dedup.css，须显式 import；否则仅在先访问过 dedup 页时靠残留样式生效。
import '../dedup/dedup.css'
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
  overscan: 4,
})

const counts = computed(() => {
  const all = list.value.items.length
  const running = list.value.items.filter((t) => {
    const s = String(t.status)
    return (
      s === 'pending' ||
      s === 'detecting' ||
      s === 'probing_native' ||
      s === 'receiving' ||
      s === 'resolving_openlist' ||
      s === 'preflighting' ||
      s === 'hashing' ||
      s === 'rapiding' ||
      s === 'uploading' ||
      s === 'cancel_requested' ||
      s === 'cleaning'
    )
  }).length
  const failed = list.value.items.filter((t) => t.status === 'failed').length
  const success = list.value.items.filter(
    (t) => t.status === 'success' || t.status === 'cleaned',
  ).length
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

const createOpen = ref(false)
const createSubmitting = ref(false)

async function onCreate(payload: Record<string, unknown>): Promise<void> {
  if (createSubmitting.value) return
  createSubmitting.value = true
  try {
    const receipt = await store.createTask(payload)
    createOpen.value = false
    toast.success(receipt.kind === 'batch' ? '批量任务已创建' : '任务已创建')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    createSubmitting.value = false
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

    <main class="dedup-page">
      <div class="dedup-inner">
        <div class="page-head">
          <MediaNav />
        </div>
        <section id="page-rapid" class="dedup-tab-panel" role="tabpanel">
          <div class="rapid-header">
            <div class="rapid-header-actions">
              <button type="button" class="btn btn-primary btn-sm" @click="createOpen = true">
                <Icon name="plus" :size="14" />
                新建转存任务
              </button>
              <router-link to="/admin/config" class="btn btn-secondary btn-sm">
                <Icon name="settings" :size="14" />
                去配置
              </router-link>
            </div>
          </div>

          <RapidStatusTabs :active="list.filter" :counts="counts" @change="store.setFilter" />

          <AsyncState
            :loading="list.loading && !list.loaded"
            :error="list.error"
            :empty="!visibleItems.length"
            loading-message="加载任务列表…"
            empty-title="暂无任务"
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
                  :data-index="index"
                  @open="store.openTask"
                  @retry="onRetry"
                  @cancel="onCancel"
                />
              </div>
            </div>
          </AsyncState>
        </section>
      </div>
    </main>

    <RapidTaskDetail />
    <RapidCreateTaskModal
      :open="createOpen"
      :submitting="createSubmitting"
      @close="createOpen = false"
      @submit="onCreate"
    />
  </div>
</template>
