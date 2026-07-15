<script setup lang="ts">
// features/crawler/components/TasksTable.vue —— 旧版蓝本：static/admin_crawler/src/pages/tasks/table.js
// 结构：.tasks-table-card > [tasks-table-head + bulk-action-bar#bulkBar + .tasks-table grid + empty-state#taskEmpty]

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import Icon from '@/components/Icon.vue'
import { useDebouncedSync } from '@/composables/useDebouncedSync'
import { useCrawlerStore } from '../store'
import { fmtFreq, formatTime, nextRunStr, paginate } from '../utils'
import { sourceLabel } from '../sourceMap'
import type { Task } from '../api'

const store = useCrawlerStore()
const toast = useToast()
const { confirm } = useConfirm()
const { tasks, filteredTasks, pagedTasks, tasksTotalPages } = storeToRefs(store)

// 搜索框防抖写回 store（经 setTasksSearch 重置到第一页），避免每次击键触发重算
const { model: searchModel, flush: flushSearch } = useDebouncedSync(
  () => tasks.value.search,
  (v) => {
    store.setTasksSearch(v)
  },
  300,
)

// 分页器（与海报墙同模式）
const pageList = computed<Array<number | '…'>>(() =>
  paginate(tasks.value.page, tasksTotalPages.value),
)
function gotoPage(p: number | '…'): void {
  if (p === '…') return
  store.setTasksPage(p)
}

const emit = defineEmits<{
  edit: [task: Task]
  new: []
}>()

const STATUS_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'running', label: '运行中' },
  { value: 'healthy', label: '健康' },
  { value: 'failed', label: '最近失败' },
  { value: 'paused', label: '已暂停' },
] as const

const STATUS_LABEL: Record<string, string> = {
  '': '状态：全部',
  running: '状态：运行中',
  healthy: '状态：健康',
  failed: '状态：最近失败',
  paused: '状态：已暂停',
}

const statusOpen = ref(false)

const statusLabel = computed(() => STATUS_LABEL[tasks.value.filterStatus] ?? '状态：全部')

function pickStatus(v: string): void {
  tasks.value.filterStatus = v as Task['enabled'] extends boolean
    ? '' | 'paused' | 'failed' | 'running' | 'healthy'
    : never
  statusOpen.value = false
}

function toggleStatusChip(): void {
  statusOpen.value = !statusOpen.value
}

// 点击筛选芯片外部时关闭状态弹层（与 WallPage 行为一致；旧版任务页缺失此逻辑导致“筛选不会收回”）
function onDocClick(e: MouseEvent): void {
  const target = e.target as HTMLElement
  if (!target.closest('.filter-chip')) statusOpen.value = false
}
onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

const totalCount = computed(() => tasks.value.items.length)
const enabledCount = computed(() => tasks.value.items.filter((t) => t.enabled).length)
const disabledCount = computed(
  () =>
    tasks.value.items.filter((t) => {
      const s = String(t.healthStatus || t.runStatus || '').toLowerCase()
      return !t.enabled || s === 'idle'
    }).length,
)

const visibleSelectedIds = computed(() => {
  const visible = new Set(filteredTasks.value.map((t) => t.id))
  return Array.from(tasks.value.selected).filter((id) => visible.has(id))
})
const visibleSelectedCount = computed(() => visibleSelectedIds.value.length)

const allSelected = computed(() => {
  const list = filteredTasks.value
  if (!list.length) return false
  return list.every((t) => tasks.value.selected.has(t.id))
})

const someSelected = computed(() => {
  if (allSelected.value) return false
  return visibleSelectedCount.value > 0
})

function rowStatus(t: Task): { key: 'idle' | 'err' | 'warn' | 'on'; text: string } {
  const s = String(t.healthStatus || t.runStatus || '').toLowerCase()
  const isIdle = !t.enabled || s === 'idle'
  const isRunning = t.enabled && s === 'running'
  const isErr = t.enabled && s === 'failed'
  if (isIdle) return { key: 'idle', text: '暂停' }
  if (isErr) return { key: 'err', text: '失败' }
  if (isRunning) return { key: 'warn', text: '运行中' }
  return { key: 'on', text: '运行' }
}

function isIdle(t: Task): boolean {
  const s = String(t.healthStatus || t.runStatus || '').toLowerCase()
  return !t.enabled || s === 'idle'
}

function isRunning(t: Task): boolean {
  const s = String(t.healthStatus || t.runStatus || '').toLowerCase()
  return t.enabled && s === 'running'
}

function sparkBars(spark: number[]): Array<{ h: number; last: boolean }> {
  const max = Math.max(1, ...spark)
  return spark.map((v, i) => ({
    h: Math.max(2, Math.round((v / max) * 100)),
    last: i === spark.length - 1,
  }))
}

function sparkCls(t: Task): string {
  if (isIdle(t)) return 'idle'
  const spark = t.spark ?? []
  if (!spark.length) return 'idle'
  const sum = spark.reduce((a, b) => a + b, 0)
  if (sum === 0) return 'bad'
  return spark[spark.length - 1] >= spark[0] ? 'good' : 'warn'
}

function healthScoreOf(t: Task): number | null {
  if (isIdle(t)) return null
  if (isRunning(t)) return 60
  return t.lastOk ? Math.min(100, 80 + Number(t.lastCount ?? 0)) : 0
}

function healthCls(t: Task): string {
  const s = healthScoreOf(t)
  if (s == null) return 'idle'
  if (s >= 85) return 'good'
  if (s >= 50) return 'warn'
  return 'bad'
}

function healthText(t: Task): string {
  const s = healthScoreOf(t)
  return s == null ? '—' : String(s)
}

function nextLabel(t: Task): string {
  if (isIdle(t)) return '未启用'
  if (t.freq === 'manual') return '仅手动'
  return nextRunStr(t.freq)
}

function lastLabel(t: Task): string {
  return t.lastRun ? formatTime(t.lastRun) : '从未'
}

function onToggleSelectAll(e: Event): void {
  const checked = (e.target as HTMLInputElement).checked
  if (checked) store.selectAllVisible()
  else store.clearTaskSelect()
}

async function onToggleEnabled(t: Task, enabled: boolean): Promise<void> {
  const r = await store.toggleTask(t.id, enabled)
  if (!r.ok) toast.error(`切换失败：${r.detail ?? ''}`)
}

async function onRun(t: Task): Promise<void> {
  toast.info(`▶ 任务「${t.name}」已开始`)
  const r = await store.runTask(t.id)
  if (r.ok) toast.success(`完成，抓到 ${r.got ?? 0} 条`)
  else toast.error(`运行失败：${r.detail ?? ''}`)
}

async function onBulk(op: 'enable' | 'disable' | 'run' | 'delete'): Promise<void> {
  const ids = visibleSelectedIds.value
  if (!ids.length) return
  if (op === 'delete') {
    const ok = await confirm({
      title: `删除 ${ids.length} 个任务？`,
      message: '此操作不可撤销。',
      okText: '删除',
      danger: true,
    })
    if (!ok) return
  }
  if (op === 'enable' || op === 'disable') {
    const enabled = op === 'enable'
    for (const id of ids) await store.toggleTask(id, enabled)
    toast.success(`已${enabled ? '启用' : '暂停'} ${ids.length} 个任务`)
  } else if (op === 'run') {
    toast.info(`▶ 启动 ${ids.length} 个任务`)
    for (const id of ids) await store.runTask(id)
    toast.success('批量运行完成')
  } else if (op === 'delete') {
    for (const id of ids) await store.deleteTask(id)
    toast.success(`已删除 ${ids.length} 个任务`)
  }
  store.clearTaskSelect()
}
</script>

<template>
  <section class="tasks-table-card">
    <div class="tasks-table-head">
      <div class="tasks-head-left">
        <h2 class="tasks-table-title">任务</h2>
        <span class="tasks-count-pill"
          ><b id="taskCount">{{ totalCount }}</b> 条</span
        >
        <span class="tasks-count-pill ok"
          ><b id="taskEnabled">{{ enabledCount }}</b> 启用</span
        >
        <span class="tasks-count-pill muted"
          ><b id="taskDisabled">{{ disabledCount }}</b> 暂停</span
        >
      </div>
      <div class="tasks-head-right">
        <div class="tasks-search">
          <Icon name="search" />
          <input
            v-model="searchModel"
            id="tasksSearch"
            type="text"
            placeholder="搜索任务名 / 来源 / 关键词…"
            aria-label="搜索任务"
            @change="flushSearch"
            @keydown.enter.prevent="flushSearch"
          />
        </div>
        <div
          class="filter-chip"
          data-filter="status"
          tabindex="0"
          role="button"
          aria-haspopup="listbox"
          :aria-expanded="statusOpen ? 'true' : 'false'"
          :class="{ open: statusOpen, 'has-value': tasks.filterStatus !== '' }"
          @click="toggleStatusChip"
          @keydown.enter.prevent="toggleStatusChip"
          @keydown.space.prevent="toggleStatusChip"
        >
          <span data-label>{{ statusLabel }}</span>
          <Icon name="caret" class="caret" />
          <div class="popover" data-popover>
            <button
              v-for="opt in STATUS_OPTIONS"
              :key="opt.value"
              class="popover-item"
              :class="{ active: tasks.filterStatus === opt.value }"
              :data-value="opt.value"
              type="button"
              @click.stop="pickStatus(opt.value)"
            >
              {{ opt.label }}
            </button>
          </div>
        </div>
        <button class="btn btn-primary" id="btnNewTask" type="button" @click="emit('new')">
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path d="M12 4v16M4 12h16" />
          </svg>
          新建任务
        </button>
      </div>
    </div>

    <div class="bulk-action-bar" id="bulkBar" :hidden="visibleSelectedCount === 0">
      <span class="bulk-count"
        ><b id="bulkCount">{{ visibleSelectedCount }}</b> 个已选中</span
      >
      <span class="bulk-divider" aria-hidden="true"></span>
      <button
        class="btn btn-sm btn-secondary"
        type="button"
        data-bulk="enable"
        @click="onBulk('enable')"
      >
        启用
      </button>
      <button
        class="btn btn-sm btn-secondary"
        type="button"
        data-bulk="disable"
        @click="onBulk('disable')"
      >
        暂停
      </button>
      <button class="btn btn-sm btn-secondary" type="button" data-bulk="run" @click="onBulk('run')">
        立即运行
      </button>
      <span class="bulk-flex"></span>
      <button
        class="btn btn-sm btn-danger-ghost"
        type="button"
        data-bulk="delete"
        @click="onBulk('delete')"
      >
        删除
      </button>
      <button
        class="btn btn-sm btn-secondary"
        type="button"
        data-bulk="clear"
        @click="store.clearTaskSelect()"
      >
        取消
      </button>
    </div>

    <div class="tasks-table" role="grid" aria-label="任务列表">
      <div class="tasks-tr tasks-thead" role="row">
        <div class="tasks-th col-check" role="columnheader">
          <input
            type="checkbox"
            id="tasksSelectAll"
            aria-label="全选"
            :checked="allSelected"
            :indeterminate.prop="someSelected"
            @change="onToggleSelectAll"
          />
        </div>
        <div class="tasks-th col-status" role="columnheader" aria-sort="none">状态</div>
        <div class="tasks-th col-name" role="columnheader" aria-sort="none">名称 / 关键词</div>
        <div class="tasks-th col-source" role="columnheader" aria-sort="none">来源 · 板块</div>
        <div class="tasks-th col-spark" role="columnheader" aria-sort="none">7d 趋势</div>
        <div class="tasks-th col-health col-num" role="columnheader" aria-sort="none">健康</div>
        <div class="tasks-th col-freq" role="columnheader" aria-sort="none">频率</div>
        <div class="tasks-th col-next" role="columnheader" aria-sort="none">下次 / 上次</div>
        <div class="tasks-th col-actions" role="columnheader"></div>
      </div>

      <div id="tasksTableBody">
        <div
          v-for="t in pagedTasks"
          :key="t.id"
          class="tasks-tr tasks-row"
          :class="{ 'is-selected': tasks.selected.has(t.id) }"
          :data-id="t.id"
          tabindex="0"
          role="row"
        >
          <div class="tasks-td col-check" role="cell">
            <input
              type="checkbox"
              data-act="select"
              :data-id="t.id"
              :checked="tasks.selected.has(t.id)"
              :aria-label="`选择 ${t.name}`"
              @change="store.toggleTaskSelect(t.id)"
            />
          </div>
          <div class="tasks-td col-status" role="cell">
            <span class="row-status-dot" :class="rowStatus(t).key" aria-hidden="true"></span>
            <span class="row-status-text" :class="rowStatus(t).key">{{ rowStatus(t).text }}</span>
          </div>
          <div class="tasks-td col-name" role="cell">
            <span class="row-name-text">{{ t.name }}</span>
            <span class="row-keywords">
              <template v-if="t.keywords && t.keywords.length">
                <span v-for="k in t.keywords" :key="k" class="kw">#{{ k }}</span>
              </template>
              <span v-else class="kw" style="color: var(--faint); opacity: 0.5"
                >按来源与板块抓取</span
              >
            </span>
          </div>
          <div class="tasks-td col-source" role="cell">
            <span class="row-sources">{{ (t.sources || []).map(sourceLabel).join(' · ') || '—' }}</span>
            <span class="row-sections">{{ (t.sections || []).join(' / ') || '—' }}</span>
          </div>
          <div class="tasks-td col-spark" role="cell">
            <div class="row-spark" :class="sparkCls(t)" aria-label="近 7 天趋势">
              <span
                v-for="(b, i) in sparkBars(t.spark || [])"
                :key="i"
                class="bar"
                :class="{ last: b.last }"
                :style="{ height: b.h + '%' }"
              ></span>
            </div>
          </div>
          <div class="tasks-td col-health col-num" :class="healthCls(t)" role="cell">
            {{ healthText(t) }}
          </div>
          <div class="tasks-td col-freq" role="cell">{{ fmtFreq(t.freq) }}</div>
          <div class="tasks-td col-next" role="cell">
            <span class="row-next-line" :class="{ idle: isIdle(t) }">{{ nextLabel(t) }}</span>
            <span class="row-last-line">上次：{{ lastLabel(t) }}</span>
          </div>
          <div class="tasks-td col-actions" role="cell">
            <label class="switch" :title="t.enabled ? '启用中' : '已暂停'">
              <input
                type="checkbox"
                data-act="toggle"
                :data-id="t.id"
                :checked="t.enabled"
                @change="onToggleEnabled(t, ($event.target as HTMLInputElement).checked)"
              />
              <span class="switch-slider"></span>
            </label>
            <button
              class="row-action run"
              type="button"
              data-act="run"
              :data-id="t.id"
              title="立即运行"
              aria-label="立即运行"
              @click="onRun(t)"
            >
              <Icon name="play" />
            </button>
            <button
              class="row-action"
              type="button"
              data-act="edit"
              :data-id="t.id"
              title="编辑"
              aria-label="编辑"
              @click="emit('edit', t)"
            >
              <svg
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7" />
                <path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z" />
              </svg>
            </button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="filteredTasks.length > 0 && tasksTotalPages > 1" class="pager" id="tasksPager">
      <button
        class="pager-btn"
        type="button"
        :disabled="tasks.page <= 1"
        aria-label="上一页"
        @click="gotoPage(tasks.page - 1)"
      >
        ‹
      </button>
      <template v-for="(p, i) in pageList" :key="i">
        <button
          v-if="p !== '…'"
          class="pager-btn"
          type="button"
          :class="{ active: p === tasks.page }"
          @click="gotoPage(p)"
        >
          {{ p }}
        </button>
        <span v-else class="pager-ellipsis">…</span>
      </template>
      <button
        class="pager-btn"
        type="button"
        :disabled="tasks.page >= tasksTotalPages"
        aria-label="下一页"
        @click="gotoPage(tasks.page + 1)"
      >
        ›
      </button>
      <span class="pager-info">共 {{ filteredTasks.length }} 条 · {{ tasksTotalPages }} 页</span>
    </div>

    <div v-if="!filteredTasks.length && !tasks.loading" class="empty-state" id="taskEmpty">
      <svg
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path d="M9 11l3 3 8-8" />
        <path d="M20 12v6a2 2 0 01-2 2H6a2 2 0 01-2-2V6a2 2 0 012-2h9" />
      </svg>
      <h3>还没有任务</h3>
      <p>点击「新建任务」开始你的第一条爬取规则</p>
    </div>
  </section>
</template>

<style scoped>
/* tasks-table.css —— Tasks 数据表私有样式（从 crawler.css 迁入）
   含 @keyframes bulkSlideIn / rowFlash（scoped 重命名）+ ≤1280/1024/768px 响应式列收缩。 */
/* 分页器按钮（.pager/.pager-info 容器由 crawler.css 全局提供；.pager-btn/.pager-ellipsis 与 WallPage 同源私有样式）。 */
.pager-btn {
  position: relative;
  min-width: 36px;
  height: 36px;
  padding: 0 10px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-base);
  transition: all var(--motion-fast) var(--easing);
}
.pager-btn::after {
  content: '';
  position: absolute;
  inset: -6px;
}
.pager-btn:hover:not(:disabled):not(.active) {
  background: rgba(255, 255, 255, 0.08);
  border-color: var(--border-strong);
}
.pager-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.pager-btn.active {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  border-color: transparent;
  color: var(--text-on-accent);
  font-weight: 600;
}
.pager-ellipsis {
  color: var(--muted);
  padding: 0 4px;
}
.tasks-table-card {
  position: relative;
  background: var(--glass-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
}
/* 顶部 accent 扫描线：与 Hero 卡同一套 HUD 语言，统一“仪表盘”观感。 */
.tasks-table-card::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--accent) 60%, transparent) 30%, color-mix(in srgb, var(--accent-2) 60%, transparent) 70%, transparent);
  opacity: 0.6;
  pointer-events: none;
  z-index: 1;
} /* 状态筛选弹层打开时放开卡片裁剪，避免 .tasks-table-card 的 overflow:hidden 截断 popover 下半（任务少/卡片矮时尤甚）。关闭后恢复裁剪，保持表格圆角。 */
.tasks-table-card:has(.filter-chip.open) {
  overflow: visible;
}
.tasks-table-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.tasks-head-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.tasks-table-title {
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--text);
  margin-right: 4px;
}
.tasks-count-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  font-size: var(--fs-xs);
  color: var(--muted);
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
}
.tasks-count-pill b {
  color: var(--text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.tasks-count-pill.ok b {
  color: var(--state-success);
}
.tasks-count-pill.muted b {
  color: var(--faint);
}
.tasks-head-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.tasks-search {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 280px;
  height: 36px;
  padding: 0 10px 0 12px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  transition: border-color var(--motion-fast) var(--easing);
}
.tasks-search:focus-within {
  border-color: var(--accent);
}
.tasks-search svg {
  width: 14px;
  height: 14px;
  color: var(--muted);
  flex-shrink: 0;
}
.tasks-search input {
  flex: 1;
  background: transparent;
  border: none;
  outline: none;
  color: var(--text);
  font-size: var(--fs-base);
}
.tasks-search input::placeholder {
  color: var(--faint);
} /* 批量操作条 */
.bulk-action-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 18px;
  background: color-mix(in srgb, var(--accent) 10%, transparent);
  border-bottom: 1px solid color-mix(in srgb, var(--accent) 30%, transparent);
  animation: bulkSlideIn 220ms var(--easing);
} /* 显式还原 hidden 属性的隐藏行为（class 选择器优先级高于 UA [hidden]） */
.bulk-action-bar[hidden] {
  display: none;
}
@keyframes bulkSlideIn {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
.bulk-count {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.bulk-count b {
  color: var(--accent-text);
  font-size: var(--fs-md);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  margin-right: 2px;
}
.bulk-divider {
  width: 1px;
  height: 14px;
  background: var(--border);
}
.bulk-flex {
  flex: 1;
} /* 表格本体（用 grid 模拟 table，方便响应式） */
.tasks-table {
  display: flex;
  flex-direction: column;
}
.tasks-tr {
  display: grid;
  grid-template-columns:
    36px
    62px
    minmax(0, 2fr)
    minmax(0, 1.5fr)
    88px
    56px
    70px
    130px
    96px;
  align-items: center;
  gap: 10px;
  padding: 0 18px;
  min-height: 48px;
  border-bottom: 1px solid var(--border);
  transition: background var(--motion-fast) var(--easing);
}
.tasks-thead {
  min-height: 36px;
  background: rgba(255, 255, 255, 0.02);
  color: var(--faint);
  font-size: var(--fs-xs);
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.6px;
}
:root[data-theme='light'] .tasks-thead {
  background: rgba(15, 23, 42, 0.02);
}
.tasks-th {
  display: flex;
  align-items: center;
  user-select: none;
}
.col-num {
  justify-content: flex-end;
}
.col-actions {
  justify-content: flex-end;
}
.tasks-row {
  cursor: pointer;
  color: var(--text);
  position: relative;
}
/* hover 时左侧点亮一条 accent 竖条（HUD 行焦点指示），比单纯换底色更有科技仪表感。 */
.tasks-row::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 3px;
  background: linear-gradient(180deg, var(--accent), var(--accent2));
  box-shadow: 0 0 10px color-mix(in srgb, var(--accent) 60%, transparent);
  opacity: 0;
  transform: scaleY(0.4);
  transition:
    opacity var(--motion-fast) var(--easing),
    transform var(--motion-fast) var(--easing);
}
.tasks-row:hover {
  background: color-mix(in srgb, var(--accent) 7%, transparent);
}
.tasks-row:hover::before {
  opacity: 1;
  transform: scaleY(1);
}
:root[data-theme='light'] .tasks-row:hover {
  background: color-mix(in srgb, var(--accent) 8%, transparent);
}
.tasks-row.is-selected {
  background: color-mix(in srgb, var(--accent) 8%, transparent);
}
.tasks-row.is-selected::before {
  opacity: 1;
  transform: scaleY(1);
}
.tasks-row.is-selected:hover {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
}
.tasks-row:last-child {
  border-bottom: none;
} /* 列内元素 */
.tasks-row .col-check input {
  cursor: pointer;
}
.tasks-row .col-status {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--muted);
}
.row-status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.row-status-dot.on {
  background: #22c55e;
  box-shadow: 0 0 6px rgba(34, 197, 94, 0.5);
}
.row-status-dot.err {
  background: #ef4444;
  box-shadow: 0 0 6px rgba(239, 68, 68, 0.5);
}
.row-status-dot.warn {
  background: #f59e0b;
  box-shadow: 0 0 6px rgba(245, 158, 11, 0.6);
  animation: rowDotPulse 1.4s ease-in-out infinite;
}
.row-status-dot.idle {
  background: var(--faint);
}
@keyframes rowDotPulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.55;
    transform: scale(1.3);
  }
}
.row-status-text.on {
  color: var(--state-success);
}
.row-status-text.err {
  color: var(--state-error);
}
.row-status-text.warn {
  color: var(--state-warning);
}
.row-status-text.idle {
  color: var(--faint);
}
.tasks-row .col-name {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.row-name-text {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-keywords {
  font-size: var(--fs-xs);
  color: var(--faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-keywords .kw {
  display: inline-block;
  margin-right: 6px;
  color: #f5c542;
}
.tasks-row .col-source {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  font-size: var(--fs-sm);
}
.row-sources {
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}
.row-sections {
  color: var(--faint);
  font-size: var(--fs-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tasks-row .col-spark {
  display: flex;
  align-items: center;
}
.row-spark {
  display: flex;
  align-items: flex-end;
  gap: 1.5px;
  height: 18px;
  width: 100%;
}
.row-spark .bar {
  flex: 1;
  min-height: 2px;
  border-radius: 1px;
  background: rgba(255, 255, 255, 0.18);
}
:root[data-theme='light'] .row-spark .bar {
  background: rgba(15, 23, 42, 0.18);
}
.row-spark.good .bar {
  background: linear-gradient(180deg, #22c55e, #16a34a);
}
.row-spark.warn .bar {
  background: linear-gradient(180deg, #f59e0b, #d97706);
}
.row-spark.bad .bar {
  background: linear-gradient(180deg, #ef4444, #dc2626);
}
.row-spark.idle .bar {
  opacity: 0.4;
}
.row-spark .bar.last {
  box-shadow: 0 0 4px currentColor;
  opacity: 1;
}
.tasks-row .col-health {
  text-align: right;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  font-size: var(--fs-base);
}
.col-health.good {
  color: var(--state-success);
}
.col-health.warn {
  color: var(--state-warning);
}
.col-health.bad {
  color: var(--state-error);
}
.col-health.idle {
  color: var(--faint);
  font-weight: 500;
}
.tasks-row .col-freq {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.tasks-row .col-next {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
  font-size: var(--fs-sm);
}
.row-next-line {
  color: var(--text);
  font-weight: 500;
}
.row-next-line.idle {
  color: var(--faint);
}
.row-last-line {
  color: var(--faint);
  font-size: var(--fs-xs);
}
.tasks-row .col-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  justify-content: flex-end;
}
.row-action {
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  background: transparent;
  border: 1px solid transparent;
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
  position: relative;
}
.row-action::after {
  content: '';
  position: absolute;
  inset: -4px;
}
.row-action svg {
  width: 14px;
  height: 14px;
}
.row-action:hover {
  color: var(--text);
  background: rgba(255, 255, 255, 0.06);
  border-color: var(--border);
}
.row-action.run:hover {
  color: var(--accent-text);
  border-color: color-mix(in srgb, var(--accent) 40%, transparent);
}
.row-action.delete:hover {
  color: var(--state-error);
  border-color: rgba(239, 68, 68, 0.4);
}
.tasks-row .switch {
  width: 32px;
  height: 18px;
}
.tasks-row .switch-slider::before {
  width: 12px;
  height: 12px;
}
.tasks-row .switch input:checked + .switch-slider::before {
  transform: translateX(14px);
} /* 高亮（从命令面板/外部跳来） */
.tasks-row.flash {
  background: color-mix(in srgb, var(--accent) 18%, transparent) !important;
  animation: rowFlash 1.2s var(--easing);
}
@keyframes rowFlash {
  0%,
  100% {
    background: color-mix(in srgb, var(--accent) 18%, transparent);
  }
  30%,
  60% {
    background: color-mix(in srgb, var(--accent) 32%, transparent);
  }
} /* 响应式：窄屏隐藏次要列 */
@media (max-width: 1280px) {
  .tasks-tr {
    grid-template-columns:
      36px 62px minmax(0, 2fr) minmax(0, 1.5fr)
      88px 56px 130px 96px;
  }
  .tasks-tr .col-freq {
    display: none;
  }
}
@media (max-width: 1024px) {
  .tasks-tr {
    grid-template-columns: 36px 62px minmax(0, 1fr) 88px 56px 96px;
  }
  .tasks-tr .col-source,
  .tasks-tr .col-next {
    display: none;
  }
}
@media (max-width: 768px) {
  .tasks-tr {
    grid-template-columns: 36px minmax(0, 1fr) 56px 96px;
  }
  .tasks-tr .col-status,
  .tasks-tr .col-spark {
    display: none;
  }
  .tasks-search {
    width: 100%;
  }
}
</style>
