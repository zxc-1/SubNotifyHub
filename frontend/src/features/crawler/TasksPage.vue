<script setup lang="ts">
// features/crawler/TasksPage.vue —— 抓取任务「控制中心」
// 结构：.legacy-page-crawler > .page#page-tasks > .page-inner > [CrawlerNav + 便当格 + 任务卡片墙] + 弹窗

import '@/styles/shared-base.css'
import './crawler.css'

import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import CrawlerNav from './components/CrawlerNav.vue'
import CrawlerSettingsModal from './components/CrawlerSettingsModal.vue'
import TasksDashboard from './components/TasksDashboard.vue'
import TasksModal from './components/TasksModal.vue'
import TaskCardGrid from './components/tasks/TaskCardGrid.vue'
import { useCrawlerStore } from './store'
import type { Task } from './api'

const store = useCrawlerStore()
const route = useRoute()
const router = useRouter()
const toast = useToast()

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
  await Promise.allSettled([store.loadTasks(), store.loadMeta(), store.loadDashboard(), store.loadDbStock()])
}

const refreshing = ref(false)
async function onRefresh(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await refreshAll()
  } finally {
    refreshing.value = false
  }
  if (!store.tasks.error) toast.success('已刷新任务数据')
}

// 与旧 SSR main.js btnEmptyNewTask 行为对齐：带 ?new=1 进来时自动打开新建弹窗。
// meta 加载后再打开，确保来源默认值能渲染 chip。
function maybeOpenNewFromQuery(): void {
  if (route.query.new !== '1') return
  onNew()
  router.replace({ path: route.path, query: {} }).catch(() => undefined)
}

onMounted(async () => {
  store.bindRefresh()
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
    <main class="page" id="page-tasks">
      <div class="tasks-aurora" aria-hidden="true"></div>
      <div class="page-inner">
        <CrawlerNav active="tasks" title="抓取任务">
          <template #actions>
            <button
              type="button"
              class="nav-icon"
              :class="{ 'is-busy': refreshing }"
              title="刷新"
              aria-label="刷新任务数据"
              @click="onRefresh"
            >
              <Icon name="refresh" />
            </button>
            <button type="button" class="nav-icon" title="设置" aria-label="设置" @click="settingsOpen = true">
              <Icon name="settings" />
            </button>
            <button id="btnNewTask" type="button" class="btn btn-primary tasks-new" aria-label="新建任务" @click="onNew">
              <Icon name="plus" :size="15" />
              <span class="nav-btn-label">新建任务</span>
            </button>
          </template>
        </CrawlerNav>

        <TasksDashboard @create="onNew" />
        <TaskCardGrid :live="store.liveRun" @edit="onEdit" />
      </div>
    </main>

    <TasksModal :open="modalOpen" :task="editingTask" @close="onClose" @saved="refreshAll" />

    <CrawlerSettingsModal :open="settingsOpen" @close="settingsOpen = false" />
  </div>
</template>

<style scoped>
#page-tasks {
  position: relative;
}
/* 顶部极光：三团与便当格同主题的色晕（正在抓取绿 / 全站 accent / 库存紫），只铺在首屏 */
.tasks-aurora {
  position: absolute;
  z-index: -1;
  top: -30px;
  left: 0;
  right: 0;
  height: 680px;
  pointer-events: none;
  background:
    radial-gradient(520px 300px at 22% 26%, rgba(52, 211, 153, 0.12), transparent 70%),
    radial-gradient(560px 300px at 70% 18%, color-mix(in srgb, var(--accent) 16%, transparent), transparent 70%),
    radial-gradient(520px 280px at 88% 70%, rgba(139, 92, 246, 0.14), transparent 70%);
}
:root[data-theme='light'] .tasks-aurora {
  opacity: 0.5;
}
.tasks-new {
  margin-left: 6px;
  box-shadow: 0 8px 24px -6px color-mix(in srgb, var(--accent) 70%, transparent);
}
@media (max-width: 767px) {
  .tasks-new.btn {
    width: 36px;
    padding: 0;
    justify-content: center;
  }
}
</style>
