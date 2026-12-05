<script setup lang="ts">
// features/subscriptions/components/BatchRunDrawer.vue —— 「运行全部启用的订阅」的结果（设计 6.2）
// 批次建立时就定下了要跑哪些订阅（后端 freeze_batch_in），逐项结果在批次任务跑的过程中原地填进去：
// 没填的是「处理中」。批次任务有事件时攒 1 秒从头重读同样多的行；名称取订阅缓存，没缓存的预读。
// 新建或复用的一轮可以点去任务中心看。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import { AbortError } from '@/api/errors'
import { describeMediaError } from '@/api/media/errors'
import { useMediaEvents, type MediaEvent } from '@/api/media/events'
import JobStatus from '@/features/media/components/JobStatus.vue'
import { useTasksApi } from '@/features/tasks/api'
import type { BatchRunItem } from '@/types/media'
import { useSubscriptionsApi } from '../api'
import { useSubscriptionsStore } from '../store'
import { batchRunItemView, subscriptionTitle } from '../subscriptionView'

const REFRESH_DEBOUNCE_MS = 1_000
const COUNTED = ['created', 'reused', 'skipped', 'failed'] as const
type Counted = (typeof COUNTED)[number]

const props = defineProps<{ batchId: string | null }>()
const emit = defineEmits<{ close: [] }>()

const api = useSubscriptionsApi()
const tasks = useTasksApi()
const store = useSubscriptionsStore()
const stream = useMediaEvents()

const items = ref<BatchRunItem[]>([])
const nextCursor = ref<number | null>(null)
const loading = ref(false)
const error = ref<unknown>(null)
const batchState = ref<string | null>(null)
let controller: AbortController | null = null
let off: (() => void) | null = null
let refreshTimer: ReturnType<typeof setTimeout> | null = null

const counts = computed(() => {
  const result: Record<Counted | 'pending', number> = {
    created: 0,
    reused: 0,
    skipped: 0,
    failed: 0,
    pending: 0,
  }
  for (const item of items.value) {
    const status = item.status
    if (status && (COUNTED as readonly string[]).includes(status)) result[status as Counted] += 1
    else result.pending += 1
  }
  return result
})
const countsText = computed(
  () =>
    `新建 ${counts.value.created} · 复用 ${counts.value.reused} · 跳过 ${counts.value.skipped} · 失败 ${counts.value.failed} · 处理中 ${counts.value.pending}`,
)

function titleOf(id: string): string | null {
  const sub = store.find(id)
  return sub ? subscriptionTitle(sub) : null
}

/** append：接着读下一页；否则从头重读，读到和现在一样多的行（结果是原地填进去的） */
async function load(append: boolean): Promise<void> {
  const id = props.batchId
  if (!id) return
  controller?.abort('superseded')
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = null
  try {
    if (append) {
      const page = await api.batchRunItems(id, nextCursor.value, request.signal)
      if (controller !== request) return
      items.value = [...items.value, ...page.items]
      nextCursor.value = page.next_cursor ?? null
    } else {
      const want = Math.max(items.value.length, 1)
      const rows: BatchRunItem[] = []
      let cursor: number | null = null
      do {
        const page = await api.batchRunItems(id, cursor, request.signal)
        if (controller !== request) return
        rows.push(...page.items)
        cursor = page.next_cursor ?? null
      } while (cursor !== null && rows.length < want)
      items.value = rows
      nextCursor.value = cursor
    }
    const missing = items.value.map((i) => i.subscription_id).filter((sid) => !store.find(sid))
    if (missing.length > 0) store.prefetch([...new Set(missing)])
  } catch (err) {
    if (controller === request && !(err instanceof AbortError)) error.value = err
  } finally {
    if (controller === request) {
      loading.value = false
      controller = null
    }
  }
}

async function loadState(id: string): Promise<void> {
  try {
    const job = await tasks.job(id)
    if (props.batchId === id) batchState.value = job.state
  } catch (err) {
    if (!(err instanceof AbortError))
      console.warn('[subscriptions] 批次任务的状态没读到，先不显示：', err)
  }
}

function onEvents(events: MediaEvent[]): void {
  for (const event of events) {
    const state = event.payload?.state
    if (typeof state === 'string') batchState.value = state
  }
  if (refreshTimer !== null) return
  refreshTimer = setTimeout(() => {
    refreshTimer = null
    void load(false)
  }, REFRESH_DEBOUNCE_MS)
}

function reset(): void {
  controller?.abort('closed')
  controller = null
  off?.()
  off = null
  if (refreshTimer !== null) clearTimeout(refreshTimer)
  refreshTimer = null
  items.value = []
  nextCursor.value = null
  batchState.value = null
  error.value = null
  loading.value = false
}

watch(
  () => props.batchId,
  (id) => {
    reset()
    if (!id) return
    off = stream.subscribe({ jobId: id, types: ['job.updated', 'job.finished'] }, onEvents)
    void loadState(id)
    void load(false)
  },
  { immediate: true },
)

onBeforeUnmount(reset)
</script>

<template>
  <Drawer :open="batchId !== null" title="运行全部启用的订阅" width="560px" @close="emit('close')">
    <div class="brd">
      <div class="brd-head">
        <span data-test="batch-state">
          <JobStatus v-if="batchState" :state="batchState" />
          <span v-else class="brd-muted">批次状态读取中</span>
        </span>
        <span class="brd-counts m-num" data-test="batch-counts">{{ countsText }}</span>
        <button
          type="button"
          class="m-btn m-btn-sm m-btn-ghost"
          data-test="batch-refresh"
          :disabled="loading"
          @click="load(false)"
        >
          刷新
        </button>
      </div>
      <p class="brd-note">
        批次建立时就定下了要跑哪些订阅；已经在跑的关联到那一轮，暂停或改过的跳过。
      </p>
      <p v-if="error" class="brd-error" role="alert">
        逐项结果没读到：{{ describeMediaError(error).message }}
      </p>
      <ul class="brd-list">
        <li v-for="item in items" :key="item.subscription_id" class="brd-row" data-test="batch-row">
          <span class="brd-name">
            <RouterLink
              v-if="titleOf(item.subscription_id)"
              :to="`/admin/subscriptions/${encodeURIComponent(item.subscription_id)}`"
              >{{ titleOf(item.subscription_id) }}</RouterLink
            >
            <code v-else>{{ item.subscription_id }}</code>
          </span>
          <span class="brd-status" :class="`is-${batchRunItemView(item).tone}`">{{
            batchRunItemView(item).label
          }}</span>
          <span v-if="batchRunItemView(item).reason" class="brd-reason">{{
            batchRunItemView(item).reason
          }}</span>
          <RouterLink
            v-if="item.child_job_id"
            class="brd-job"
            :to="`/admin/tasks?job=${encodeURIComponent(item.child_job_id)}`"
            >查看这一轮</RouterLink
          >
        </li>
      </ul>
      <p v-if="!loading && !error && items.length === 0" class="brd-muted">
        这个批次里没有订阅（没有启用中的订阅）。
      </p>
      <button
        v-if="nextCursor !== null"
        type="button"
        class="m-btn m-btn-sm m-btn-glass brd-more"
        data-test="batch-more"
        :disabled="loading"
        @click="load(true)"
      >
        {{ loading ? '加载中…' : '加载更多' }}
      </button>
    </div>
  </Drawer>
</template>

<style scoped>
.brd {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.brd-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 14px;
}
.brd-counts {
  flex: 1;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.brd-note,
.brd-muted {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.brd-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.brd-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.brd-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 12px;
  padding: 9px 2px;
  border-bottom: 1px solid var(--m-line);
  font-size: var(--fs-sm);
}
.brd-name {
  flex: 1;
  min-width: 140px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.brd-name a {
  color: var(--m-text);
  text-decoration: none;
}
.brd-name a:hover {
  color: var(--accent);
}
.brd-status {
  color: var(--m-text-2);
}
.brd-status.is-success {
  color: var(--state-success);
}
.brd-status.is-danger {
  color: var(--state-error);
}
.brd-status.is-info {
  color: var(--accent-2);
}
.brd-reason {
  flex-basis: 100%;
  color: var(--m-text-3);
}
.brd-job {
  color: var(--accent);
  text-decoration: none;
}
.brd-more {
  align-self: center;
}
</style>
