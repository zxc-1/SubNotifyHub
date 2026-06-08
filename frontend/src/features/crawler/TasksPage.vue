<script setup lang="ts">
// features/crawler/TasksPage.vue —— 旧版蓝本：templates/pages/admin_crawler.html #page-tasks
// 结构：.legacy-page-crawler > .page#page-tasks > .page-inner > [TasksDashboard + TasksTable] + taskModal

import '@/styles/shared-base.css'
import './crawler.css'
import './crawler-subnav.css'

import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import CrawlerTabSeg from './components/CrawlerTabSeg.vue'
import CrawlerSettingsModal from './components/CrawlerSettingsModal.vue'
import TasksDashboard from './components/TasksDashboard.vue'
import TasksTable from './components/TasksTable.vue'
import TasksModal from './components/TasksModal.vue'
import { useCrawlerStore } from './store'
import type { Task } from './api'
import { useBodyScrollState } from '@/composables/useBodyScrollState'

// 旧 admin_crawler/src/main.js 在 tasks 页 scroll > 120 时写 body.header-compact，
// crawler.css 内的 page-title 压缩态规则消费这个 class。scrolled 由 App.vue 全局处理。
useBodyScrollState({ scrolled: null, compact: 120 })

const store = useCrawlerStore()
const route = useRoute()
const router = useRouter()

const modalOpen = ref(false)
const editingTask = ref<Task | null>(null)
const settingsOpen = ref(false)

function onNew(): void {
  editingTask.value = null
  modalOpen.value = true
}
function onEdit(t: Task): void {
  editingTask.value = t
  modalOpen.value = true
}
function onClose(): void {
  modalOpen.value = false
  editingTask.value = null
}

async function refreshAll(): Promise<void> {
  await Promise.allSettled([
    store.loadTasks(),
    store.loadMeta(),
    store.loadDashboard(),
    store.loadDbStock(),
  ])
}

// 与旧 SSR main.js btnEmptyNewTask 行为对齐：
// 跳到任务页时若带 ?new=1 query，自动打开新建 modal。
// meta 加载后再打开，确保 source 默认值能渲染 chip。
function maybeOpenNewFromQuery(): void {
  if (route.query.new !== '1') return
  onNew()
  router.replace({ path: route.path, query: {} }).catch(() => undefined)
}

onMounted(async () => {
  await refreshAll()
  maybeOpenNewFromQuery()
})
watch(
  () => route.query.new,
  (v) => {
    if (v === '1' && !modalOpen.value) maybeOpenNewFromQuery()
  },
)
onBeforeUnmount(() => {
  store.dispose()
})
</script>

<template>
  <div class="legacy-page-crawler">
    <CrawlerTabSeg>
      <template #actions>
        <button
          type="button"
          class="icon-btn"
          title="刷新任务数据"
          aria-label="刷新任务数据"
          @click="refreshAll"
        >
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path d="M21 12a9 9 0 1 1-2.64-6.36" />
            <polyline points="21 3 21 9 15 9" />
          </svg>
        </button>
        <button
          type="button"
          class="icon-btn"
          title="设置"
          aria-label="设置"
          @click="settingsOpen = true"
        >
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
    <main class="page" id="page-tasks">
      <div class="page-inner">
        <TasksDashboard />
        <TasksTable @new="onNew" @edit="onEdit" />
      </div>
    </main>

    <TasksModal :open="modalOpen" :task="editingTask" @close="onClose" @saved="refreshAll" />

    <CrawlerSettingsModal :open="settingsOpen" @close="settingsOpen = false" />
  </div>
</template>
