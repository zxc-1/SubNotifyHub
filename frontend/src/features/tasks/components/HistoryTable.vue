<script setup lang="ts">
// features/tasks/components/HistoryTable.vue —— 历史：已结束的任务（view=history），按状态、类型、来源、
// 关键词（任务名里的一段，或完整的任务 ID）筛选。
// 有任务结束时（refreshKey 变了）过 3 秒重读第一页；用户已经翻到后面几页就不自动刷新，免得位置被冲掉。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useCursorList } from '@/api/media/pagination'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import { jobTitle, kindLabel, kindOptions } from '@/features/media/jobPresentation'
import type { JobView } from '@/types/media'
import { useTasksApi } from '../api'
import { formatDateTime } from '@/utils/format'
import { ago, durationsText, originLabel } from '../taskView'

const PAGE = 50
const REFRESH_DELAY_MS = 3000
const KEYWORD_DEBOUNCE_MS = 350
const KINDS = kindOptions()
const ORIGINS = ['admin_api', 'scheduler', 'telegram', 'forward', 'import']

const props = defineProps<{ refreshKey: number; now: number }>()
const emit = defineEmits<{ open: [jobId: string] }>()

interface Filters {
  state: string
  kind: string
  origin: string
  q: string
}
const filters = ref<Filters>({ state: '', kind: '', origin: '', q: '' })

const net = useTasksApi()
const { items, hasMore, loading, loaded, total, error, reset, loadMore, retry } = useCursorList<
  JobView,
  Filters
>(
  (f, cursor, signal) =>
    net.jobs(
      {
        view: 'history',
        limit: PAGE,
        cursor,
        state: f.state || undefined,
        kind: f.kind || undefined,
        origin: f.origin || undefined,
        q: f.q || undefined,
      },
      signal,
    ),
  { ...filters.value },
)

// 关键词停手 350 毫秒再搜、回车立刻搜（和秒传页的搜索一样）；前后空白不算，没变就不重读
const keyword = ref('')
let keywordTimer: ReturnType<typeof setTimeout> | null = null
function cancelKeywordTimer(): void {
  if (keywordTimer !== null) clearTimeout(keywordTimer)
  keywordTimer = null
}
function applyKeyword(): void {
  cancelKeywordTimer()
  filters.value.q = keyword.value.trim()
}
watch(keyword, (text) => {
  cancelKeywordTimer()
  if (text.trim() !== filters.value.q) keywordTimer = setTimeout(applyKeyword, KEYWORD_DEBOUNCE_MS)
})

/** 用户点过「加载更多」以后不再自动刷新，直到筛选变化重新从头读 */
let extended = false
function fromStart(next?: Filters): void {
  extended = false
  void reset(next)
}
function more(): void {
  extended = true
  void loadMore()
}

fromStart()
watch(filters, (f) => fromStart({ ...f }), { deep: true })

let refreshTimer: ReturnType<typeof setTimeout> | null = null
watch(
  () => props.refreshKey,
  () => {
    if (refreshTimer !== null) return
    refreshTimer = setTimeout(() => {
      refreshTimer = null
      if (!extended) void reset()
    }, REFRESH_DELAY_MS)
  },
)
onBeforeUnmount(() => {
  if (refreshTimer !== null) clearTimeout(refreshTimer)
  cancelKeywordTimer()
})

/** 结束时间写多久以前，悬停看绝对时间；没结束时间的写「—」 */
function finished(job: JobView): { iso: string; text: string; title: string } | null {
  const at = Date.parse(job.finished_at ?? '')
  if (!job.finished_at || !Number.isFinite(at)) return null
  return { iso: job.finished_at, text: ago(at, props.now), title: formatDateTime(at) }
}
const rows = computed(() => items.value.map((job) => ({ job, end: finished(job) })))
</script>

<template>
  <div class="tc-history">
    <div class="tc-history-filters">
      <select
        v-model="filters.state"
        class="m-select"
        data-filter="state"
        aria-label="按状态筛选历史"
      >
        <option value="">全部状态</option>
        <option value="succeeded">完成</option>
        <option value="failed">失败</option>
        <option value="partial_success">部分完成</option>
        <option value="cancelled">已取消</option>
      </select>
      <select
        v-model="filters.kind"
        class="m-select"
        data-filter="kind"
        aria-label="按类型筛选历史"
      >
        <option value="">全部类型</option>
        <option v-for="k in KINDS" :key="k.value" :value="k.value">{{ k.label }}</option>
      </select>
      <select
        v-model="filters.origin"
        class="m-select"
        data-filter="origin"
        aria-label="按来源筛选历史"
      >
        <option value="">全部来源</option>
        <option v-for="o in ORIGINS" :key="o" :value="o">{{ originLabel(o) }}</option>
      </select>
      <input
        v-model="keyword"
        type="search"
        class="m-input tc-history-search"
        data-filter="q"
        maxlength="200"
        placeholder="任务名或任务 ID"
        aria-label="按任务名或任务 ID 搜索历史"
        autocomplete="off"
        spellcheck="false"
        @keydown.enter.prevent="applyKeyword"
      />
    </div>

    <div v-if="error" class="tc-history-error">
      <ErrorDetail :error="error" />
      <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="retry">重试</button>
    </div>
    <table v-if="items.length > 0" class="tc-history-table m-card">
      <thead>
        <tr>
          <th scope="col">任务</th>
          <th scope="col">状态</th>
          <th scope="col">来源</th>
          <th scope="col">结束</th>
          <th scope="col">耗时</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="{ job, end } in rows" :key="job.job_id" :data-history-row="job.job_id">
          <td>
            <button type="button" class="tc-history-open" @click="emit('open', job.job_id)">
              <strong>{{ jobTitle(job) }}</strong>
              <small>{{ kindLabel(job.kind) }}</small>
            </button>
          </td>
          <td><JobStatus :state="job.state" /></td>
          <td>{{ originLabel(job.context.origin) }}</td>
          <td>
            <time v-if="end" :datetime="end.iso" :title="end.title">{{ end.text }}</time>
            <template v-else>—</template>
          </td>
          <td class="m-num">{{ durationsText(job.active_duration_ms, job.wall_duration_ms) }}</td>
        </tr>
      </tbody>
    </table>
    <p v-else-if="loaded && !error" class="tc-empty m-card">没有符合条件的历史任务</p>
    <LoadMore
      v-if="items.length > 0"
      :has-more="hasMore"
      :loading="loading"
      :loaded="items.length"
      :total="total"
      @more="more"
    />
  </div>
</template>

<style scoped>
.tc-history-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
.tc-history-filters .m-select {
  width: auto;
}
.tc-history-search {
  flex: 1 1 200px;
  max-width: 280px;
}
.tc-history-error {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.tc-history-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: var(--fs-sm);
}
.tc-history-table th {
  padding: 10px 14px;
  text-align: left;
  font-weight: 500;
  color: var(--m-text-3);
  border-bottom: 1px solid var(--m-line);
}
.tc-history-table td {
  padding: 10px 14px;
  color: var(--m-text-2);
  vertical-align: middle;
}
.tc-history-table tbody tr + tr td {
  border-top: 1px solid var(--m-line);
}
.tc-history-open {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0;
  text-align: left;
  color: inherit;
  font: inherit;
  background: none;
  border: 0;
  cursor: pointer;
}
.tc-history-open strong {
  color: var(--m-text);
  font-weight: 500;
}
.tc-history-open small {
  color: var(--m-text-3);
}
.tc-history-open:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.tc-empty {
  margin: 0;
  padding: 18px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
  text-align: center;
}
@media (max-width: 768px) {
  .tc-history-table thead {
    display: none;
  }
  .tc-history-table,
  .tc-history-table tbody,
  .tc-history-table tr,
  .tc-history-table td {
    display: block;
  }
  .tc-history-table tr {
    padding: 10px 14px;
  }
  .tc-history-table td {
    display: inline-block;
    padding: 4px 12px 0 0;
  }
  .tc-history-table td:first-child {
    display: block;
    padding-top: 0;
  }
  .tc-history-table tbody tr + tr td {
    border-top: 0;
  }
  .tc-history-table tbody tr + tr {
    border-top: 1px solid var(--m-line);
  }
}
</style>
