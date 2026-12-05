<script setup lang="ts">
// features/crawler/components/tasks/TaskCardGrid.vue —— 任务卡片墙（取代原表格）
// 工具条：标题 + 计数 + 状态分段 + 搜索 + 「选择」；选择模式下点卡片即勾选，底部浮出批量操作条。
// 筛选 / 搜索 / 分页 / 选择沿用 store 的同一套状态（与旧表格一致）。

import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Icon from '@/components/Icon.vue'
import EmptyState from '@/components/EmptyState.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useDebouncedSync } from '@/composables/useDebouncedSync'
import { useToast } from '@/composables/useToast'
import CrawlerSeg from '../CrawlerSeg.vue'
import CrawlerPager from '../CrawlerPager.vue'
import TaskCard from './TaskCard.vue'
import { useCrawlerStore } from '../../store'
import { revealTasksGrid, useTaskActions } from '../../useTaskActions'
import type { LiveRun, Task } from '../../api'

defineProps<{ live: LiveRun | null }>()
const emit = defineEmits<{ edit: [task: Task] }>()

const store = useCrawlerStore()
const toast = useToast()
const { confirm } = useConfirm()
const { runTask, toggleTask } = useTaskActions()
const { tasks, filteredTasks, pagedTasks, tasksTotalPages } = storeToRefs(store)

type StatusFilter = '' | 'running' | 'failed' | 'paused'
const FILTER_OPTIONS: ReadonlyArray<{ value: StatusFilter; label: string }> = [
  { value: '', label: '全部' },
  { value: 'running', label: '运行中' },
  { value: 'failed', label: '失败' },
  { value: 'paused', label: '已暂停' },
]
function setFilter(v: string): void {
  tasks.value.filterStatus = v as StatusFilter
  store.setTasksPage(1)
}

// 搜索框防抖写回 store（经 setTasksSearch 回到第一页）
const { model: searchModel, flush: flushSearch } = useDebouncedSync(
  () => tasks.value.search,
  (v) => store.setTasksSearch(v),
  300,
)

const hasFilter = computed(() => Boolean(tasks.value.filterStatus || tasks.value.search.trim()))
const countText = computed(() =>
  hasFilter.value ? `${filteredTasks.value.length} / ${tasks.value.items.length}` : String(tasks.value.items.length),
)
function clearFilters(): void {
  store.setTasksSearch('')
  tasks.value.filterStatus = ''
}

// ----- 选择模式与批量操作 -----
const selecting = ref(false)
const bulkBusy = ref(false)
function exitSelecting(): void {
  selecting.value = false
  store.clearTaskSelect()
}
function toggleSelecting(): void {
  if (selecting.value) exitSelecting()
  else selecting.value = true
}
const selectedIds = computed(() => {
  const visible = new Set(filteredTasks.value.map((t) => t.id))
  return [...tasks.value.selected].filter((id) => visible.has(id))
})
const allSelected = computed(() => filteredTasks.value.length > 0 && selectedIds.value.length === filteredTasks.value.length)
function toggleSelectAll(): void {
  if (allSelected.value) store.clearTaskSelect()
  else store.selectAllVisible()
}

async function countFailures(ids: string[], fn: (id: string) => Promise<{ ok: boolean }>): Promise<number> {
  let failed = 0
  for (const id of ids) if (!(await fn(id)).ok) failed++
  return failed
}
// 后端逐个跑；store.runTasks 按顺序提交（同时最多 2 个请求在路上），离开页面也会提交完。
// 等不到结果的抓取仍在后台（返回 running），单独计数，不算失败也不算完成；
// 没跑完又没有后台 worker 接着跑的（stranded）也单独计数，剩下的要等采集服务运行。
interface RunCounts {
  failed: number
  running: number
  stranded: number
}
async function runAll(ids: string[]): Promise<RunCounts> {
  const results = await store.runTasks(ids)
  return {
    failed: results.filter((r) => !r.running && !r.ok).length,
    running: results.filter((r) => r.running && !r.stranded).length,
    stranded: results.filter((r) => r.stranded).length,
  }
}
function reportRuns(total: number, { failed, running, stranded }: RunCounts): void {
  if (!failed && !running && !stranded) {
    toast.success('批量运行完成')
    return
  }
  const parts = [`${total - failed - running - stranded} 个完成`]
  if (failed) parts.push(`${failed} 个失败`)
  if (running) parts.push(`${running} 个还在后台抓取`)
  if (stranded) parts.push(`${stranded} 个没跑完，剩下的要等采集服务运行`)
  const msg = `批量运行：${parts.join('，')}`
  if (failed) toast.error(msg)
  else toast.info(msg)
}
function report(verb: string, total: number, failed: number): void {
  if (failed) toast.error(`${verb}失败 ${failed} 个，成功 ${total - failed} 个`)
  else toast.success(`已${verb} ${total} 个任务`)
}

async function onBulk(op: 'enable' | 'disable' | 'run' | 'delete'): Promise<void> {
  const ids = selectedIds.value
  if (!ids.length || bulkBusy.value) return
  if (op === 'delete') {
    const ok = await confirm({ title: `删除 ${ids.length} 个任务？`, message: '此操作不可撤销。', okText: '删除', danger: true })
    if (!ok) return
  }
  bulkBusy.value = true
  try {
    if (op === 'run') {
      toast.info(`▶ 启动 ${ids.length} 个任务`)
      reportRuns(ids.length, await runAll(ids))
    } else if (op === 'delete') {
      report('删除', ids.length, await countFailures(ids, store.deleteTask))
    } else {
      const enabled = op === 'enable'
      report(enabled ? '启用' : '暂停', ids.length, await countFailures(ids, (id) => store.toggleTask(id, enabled)))
    }
  } finally {
    bulkBusy.value = false
  }
  exitSelecting()
}

function gotoPage(p: number): void {
  store.setTasksPage(p)
  revealTasksGrid()
}
</script>

<template>
  <section id="tasksGrid" class="tg-root" :class="{ 'is-selecting': selecting }" aria-labelledby="tasksGridTitle">
    <div class="tg-bar">
      <h2 id="tasksGridTitle" class="tg-title">任务</h2>
      <span class="tg-count" data-test="tasks-count">{{ countText }}</span>
      <CrawlerSeg
        class="tg-filter"
        size="sm"
        label="按状态筛选任务"
        :model-value="tasks.filterStatus"
        :options="FILTER_OPTIONS"
        data-test="tasks-filter"
        @update:model-value="setFilter"
      />
      <label class="tg-search">
        <Icon name="search" :size="14" />
        <input
          id="tasksSearch"
          v-model="searchModel"
          type="text"
          placeholder="搜索任务、来源或关键词"
          aria-label="搜索任务"
          autocomplete="off"
          spellcheck="false"
          @change="flushSearch"
          @keydown.enter.prevent="flushSearch"
        />
      </label>
      <button type="button" class="tg-select" data-test="tasks-select-mode" :disabled="!tasks.items.length" @click="toggleSelecting">
        {{ selecting ? '完成' : '选择' }}
      </button>
    </div>

    <div v-if="tasks.loading && !tasks.items.length" class="tg-grid" aria-busy="true">
      <div v-for="i in 6" :key="i" class="tg-skel" aria-hidden="true"></div>
    </div>
    <EmptyState v-else-if="tasks.error && !tasks.items.length" class="tg-empty" icon="alert" title="加载失败" :description="tasks.error">
      <button type="button" class="btn btn-secondary" @click="store.loadTasks()">重试</button>
    </EmptyState>
    <EmptyState
      v-else-if="!tasks.items.length"
      id="taskEmpty"
      class="tg-empty"
      icon="layers"
      title="还没有任务"
      description="点右上角「新建任务」，按来源、板块与关键词开始第一条抓取规则"
    />
    <EmptyState v-else-if="!filteredTasks.length" class="tg-empty" title="没有匹配的任务" description="换个关键词，或清除状态筛选">
      <button type="button" class="btn btn-secondary" @click="clearFilters">清除筛选</button>
    </EmptyState>
    <div v-else class="tg-grid">
      <TaskCard
        v-for="t in pagedTasks"
        :key="t.id"
        :task="t"
        :live="live"
        :queued="store.pendingRuns.has(t.id)"
        :selecting="selecting"
        :selected="tasks.selected.has(t.id)"
        @edit="emit('edit', t)"
        @run="runTask(t)"
        @toggle="toggleTask(t, $event)"
        @select="store.toggleTaskSelect(t.id)"
      />
    </div>

    <CrawlerPager
      v-if="filteredTasks.length && tasksTotalPages > 1"
      id="tasksPager"
      class="tg-pager"
      :page="tasks.page"
      :total-pages="tasksTotalPages"
      @go="gotoPage"
    />

    <div v-if="selecting" id="bulkBar" class="tg-bulk" role="toolbar" aria-label="批量操作">
      <b class="tg-bulk-count" aria-live="polite">已选 {{ selectedIds.length }} 个</b>
      <button type="button" data-bulk="all" @click="toggleSelectAll">{{ allSelected ? '全不选' : '全选' }}</button>
      <span class="tg-bulk-sep" aria-hidden="true"></span>
      <button type="button" data-bulk="enable" :disabled="!selectedIds.length || bulkBusy" @click="onBulk('enable')">启用</button>
      <button type="button" data-bulk="disable" :disabled="!selectedIds.length || bulkBusy" @click="onBulk('disable')">暂停</button>
      <button type="button" data-bulk="run" :disabled="!selectedIds.length || bulkBusy" @click="onBulk('run')">立即运行</button>
      <button type="button" class="is-danger" data-bulk="delete" :disabled="!selectedIds.length || bulkBusy" @click="onBulk('delete')">删除</button>
      <button type="button" class="tg-bulk-x" data-bulk="clear" title="退出选择" aria-label="退出选择" @click="exitSelecting">
        <Icon name="x" :size="15" />
      </button>
    </div>
  </section>
</template>

<style scoped>
.tg-root {
  margin-top: 34px;
  /* 吸顶 TopBar 不遮住「只看失败」/ 翻页滚到的标题 */
  scroll-margin-top: 96px;
}
.tg-bar {
  display: flex;
  align-items: center;
  gap: 12px;
}
.tg-title {
  font-size: 17px;
  font-weight: 650;
  letter-spacing: -0.01em;
  color: var(--text);
}
.tg-count {
  height: 22px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-variant-numeric: tabular-nums;
  color: var(--muted);
  background: var(--surface-2);
}
.tg-search {
  flex: 0 1 280px;
  height: 36px;
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  color: var(--text-faint);
  background: var(--surface-1);
  border: 1px solid var(--border);
  transition:
    border-color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.tg-search:focus-within {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
  background: var(--surface-2);
}
.tg-search input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  font-size: var(--fs-base);
}
.tg-search input::placeholder {
  color: var(--text-faint);
}
.tg-select {
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
  transition: background var(--motion-fast) var(--easing);
}
.tg-select:hover:not(:disabled) {
  background: var(--surface-3);
}
.tg-select:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.tg-root.is-selecting .tg-select {
  color: var(--bg);
  background: var(--text);
  box-shadow: none;
}

.tg-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-top: 16px;
}
.tg-skel {
  height: 196px;
  border-radius: 20px;
  background: linear-gradient(100deg, var(--surface-1) 30%, var(--surface-2) 50%, var(--surface-1) 70%) 0 0 / 300% 100%;
  animation: tg-shine 1.6s linear infinite;
}
@keyframes tg-shine {
  to {
    background-position: -150% 0;
  }
}
.tg-empty {
  margin-top: 24px;
  border-radius: 20px;
  border: 1px dashed var(--border);
}
.tg-pager {
  margin-top: 36px;
}
/* 选择模式留出浮动操作条的位置 */
.tg-root.is-selecting {
  padding-bottom: 72px;
}

/* 批量操作条：底部居中浮起的玻璃胶囊 */
.tg-bulk {
  position: fixed;
  left: 50%;
  bottom: calc(24px + env(safe-area-inset-bottom));
  z-index: var(--z-dock);
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 4px;
  max-width: calc(100vw - 24px);
  padding: 6px 6px 6px 18px;
  border-radius: var(--radius-pill);
  background: rgba(24, 25, 31, 0.92);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.12),
    0 20px 50px rgba(0, 0, 0, 0.6);
  font-size: var(--fs-base);
  animation: tg-rise var(--motion-base) var(--easing);
}
:root[data-theme='light'] .tg-bulk {
  background: rgba(255, 255, 255, 0.94);
  box-shadow:
    0 0 0 1px rgba(15, 23, 42, 0.1),
    0 20px 50px -10px rgba(15, 23, 42, 0.35);
}
.tg-bulk-count {
  margin-right: 8px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
  color: var(--text-strong);
}
.tg-bulk button {
  height: 34px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  white-space: nowrap;
  font-weight: 600;
  color: var(--text);
  transition: background var(--motion-fast) var(--easing);
}
.tg-bulk button:hover:not(:disabled) {
  background: var(--surface-3);
}
.tg-bulk button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.tg-bulk button.is-danger {
  color: #fb7185;
}
:root[data-theme='light'] .tg-bulk button.is-danger {
  color: #e11d48;
}
.tg-bulk .tg-bulk-x {
  width: 34px;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
}
.tg-bulk-sep {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: var(--border);
}
@keyframes tg-rise {
  from {
    opacity: 0;
    transform: translate(-50%, 12px);
  }
}

@media (max-width: 1100px) {
  .tg-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 767px) {
  .tg-root {
    margin-top: 26px;
  }
  .tg-bar {
    flex-wrap: wrap;
    row-gap: 10px;
  }
  .tg-select {
    margin-left: auto;
  }
  .tg-filter {
    order: 3;
    flex: 1 1 100%;
  }
  .tg-search {
    order: 4;
    flex: 1 1 100%;
    margin-left: 0;
  }
  .tg-grid {
    grid-template-columns: 1fr;
  }
  .tg-bulk {
    flex-wrap: wrap;
    justify-content: center;
    width: max-content;
    padding: 6px 10px;
    border-radius: 22px;
  }
  .tg-bulk-count {
    flex-basis: 100%;
    margin: 4px 0 2px;
    text-align: center;
  }
  .tg-bulk-sep {
    display: none;
  }
}
</style>
