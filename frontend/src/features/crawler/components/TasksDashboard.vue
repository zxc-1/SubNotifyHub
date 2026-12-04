<script setup lang="ts">
// features/crawler/components/TasksDashboard.vue —— 任务页「控制中心」便当格
// 显式摆位：正在抓取 2×2，右侧四块 1×1，底行抓取量通栏（自动排布会在 hero 右侧留洞）。
// 数据由 TasksPage.refreshAll 统一加载；24 小时入库与节律钟固定用 range=day，抓取量跟随档位。

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import './tasks/tasks-tiles.css'
import LiveTile from './tasks/LiveTile.vue'
import IngestTile from './tasks/IngestTile.vue'
import AttentionTile from './tasks/AttentionTile.vue'
import RhythmTile from './tasks/RhythmTile.vue'
import LibraryTile from './tasks/LibraryTile.vue'
import VolumeTile from './tasks/VolumeTile.vue'
import { useCrawlerStore } from '../store'
import { revealTasksGrid, useTaskActions } from '../useTaskActions'
import { localRhythm } from '../tasksViz'
import type { DashRange, Task } from '../api'

const emit = defineEmits<{ create: [] }>()

const store = useCrawlerStore()
const { dash, tasks, meta, liveRun } = storeToRefs(store)
const { runTask } = useTaskActions()

function runMs(t: Task | null | undefined): number {
  const v = Number(t?.lastRun)
  if (!Number.isFinite(v) || v <= 0) return 0
  return v < 1e12 ? v * 1000 : v
}

// 空闲态展示的任务：最近一次运行的；都没跑过时取第一个启用的
const lastTask = computed<Task | null>(() => {
  const list = tasks.value.items
  let best: Task | null = null
  for (const t of list) if (runMs(t) > runMs(best)) best = t
  return best ?? list.find((t) => t.enabled) ?? list[0] ?? null
})

// 节律钟按本地小时点亮当前格、正在抓取的已运行时长；每分钟校一次
const now = ref(new Date())
let clock: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  clock = setInterval(() => (now.value = new Date()), 60_000)
})
// 有正在抓取或排队的任务时轮询「正在抓取」：后端只在 run 开始 / 结束时推送，中间的作业进度要拉才会动。
// 走只查 run 的 /task-dash/live；进度不动时 5 → 10 → 20 → 30 秒退避（卡住的 run 不会被无限地每 5 秒查一次），
// 进度一动回到 5 秒；页面在后台时暂停。全部跑完时由 store 决定要不要补刷新（结束推送已经拉过整份就不再拉）。
const LIVE_POLL_MIN_MS = 5_000
const LIVE_POLL_MAX_MS = 30_000
let livePoll: ReturnType<typeof setTimeout> | null = null
let liveDelay = LIVE_POLL_MIN_MS
let liveKey = ''
let alive = true
const liveSnapshotKey = (): string => {
  const r = liveRun.value
  return r ? `${r.plan_id ?? ''}|${r.progress_text ?? ''}|${r.progress_pct ?? ''}|${dash.value.queued}` : `idle|${dash.value.queued}`
}
const shouldPoll = computed(() => liveRun.value != null || dash.value.queued > 0 || store.pendingRuns.size > 0)
function stopLivePoll(): void {
  if (livePoll) clearTimeout(livePoll)
  livePoll = null
}
function scheduleLivePoll(): void {
  stopLivePoll()
  if (!alive || !shouldPoll.value || document.visibilityState === 'hidden') return
  livePoll = setTimeout(async () => {
    livePoll = null
    await store.loadLiveRun()
    const key = liveSnapshotKey()
    liveDelay = key === liveKey ? Math.min(liveDelay * 2, LIVE_POLL_MAX_MS) : LIVE_POLL_MIN_MS
    liveKey = key
    scheduleLivePoll()
  }, liveDelay)
}
watch(
  shouldPoll,
  (on, was) => {
    if (on) {
      liveDelay = LIVE_POLL_MIN_MS
      liveKey = liveSnapshotKey()
      if (!livePoll) scheduleLivePoll()
      return
    }
    stopLivePoll()
    if (was) store.refreshAfterLivePollStops()
  },
  { immediate: true },
)
// 排队的下一个开始跑时，上一个任务已经跑完：刷新任务卡拿到它的终态
watch(
  () => liveRun.value?.plan_id,
  (now, before) => {
    if (now && before && now !== before) void store.loadTasks()
  },
)
async function onVisibility(): Promise<void> {
  if (document.visibilityState === 'hidden') return stopLivePoll()
  if (!shouldPoll.value) return
  liveDelay = LIVE_POLL_MIN_MS
  await store.loadLiveRun()
  liveKey = liveSnapshotKey()
  scheduleLivePoll()
}
document.addEventListener('visibilitychange', onVisibility)
onBeforeUnmount(() => {
  alive = false
  if (clock) clearInterval(clock)
  stopLivePoll()
  document.removeEventListener('visibilitychange', onVisibility)
})
const rhythm = computed(() => localRhythm(dash.value.day?.rhythm ?? [], now.value.getTimezoneOffset()))

function onFilterFailed(): void {
  store.setTasksSearch('')
  tasks.value.filterStatus = 'failed'
  store.setTasksPage(1)
  revealTasksGrid()
}
function onRun(id: string): void {
  const t = tasks.value.items.find((x) => x.id === id)
  if (t) void runTask(t)
}
</script>

<template>
  <section class="bt-grid" data-test="tasks-bento" aria-labelledby="tasksBentoTitle">
    <h2 id="tasksBentoTitle" class="sr-only">抓取概览</h2>
    <LiveTile
      class="bt-live"
      :live="liveRun"
      :last-task="lastTask"
      :queued="dash.queued"
      :now="now.getTime()"
      @run="onRun"
      @create="emit('create')"
    />
    <IngestTile class="bt-ingest" :daily="dash.day?.daily ?? []" />
    <AttentionTile class="bt-alert" :tasks="tasks.items" @filter-failed="onFilterFailed" />
    <RhythmTile class="bt-rhythm" :rhythm="rhythm" :now-hour="now.getHours()" />
    <LibraryTile
      class="bt-library"
      :stock="dash.dbStock"
      :source="dash.dbSource"
      :sources="meta.sources ?? []"
      @source="store.setDbSource"
    />
    <VolumeTile
      class="bt-volume"
      :daily="dash.data?.daily ?? []"
      :range="dash.range"
      @range="(r: DashRange) => store.setDashRange(r)"
    />
  </section>
</template>

<style scoped>
.bt-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-template-rows: 226px 226px 252px;
  gap: 14px;
  margin-top: 20px;
}
.bt-live {
  grid-column: 1 / 3;
  grid-row: 1 / 3;
}
.bt-ingest {
  grid-column: 3;
  grid-row: 1;
}
.bt-alert {
  grid-column: 4;
  grid-row: 1;
}
.bt-rhythm {
  grid-column: 3;
  grid-row: 2;
}
.bt-library {
  grid-column: 4;
  grid-row: 2;
}
.bt-volume {
  grid-column: 1 / 5;
  grid-row: 3;
}
@media (max-width: 1100px) {
  .bt-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    grid-template-rows: none;
    grid-auto-rows: 226px;
  }
  .bt-grid > .bt-tile {
    grid-column: auto;
    grid-row: auto;
  }
  .bt-grid > .bt-live {
    grid-column: 1 / -1;
    grid-row: span 2;
  }
  .bt-grid > .bt-volume {
    grid-column: 1 / -1;
    grid-row: span 1;
  }
}
@media (max-width: 767px) {
  .bt-grid {
    grid-template-columns: 1fr;
    grid-auto-rows: auto;
    margin-top: 16px;
  }
  .bt-grid > .bt-live {
    grid-row: auto;
  }
  .bt-grid > .bt-tile {
    min-height: 200px;
  }
  .bt-grid > .bt-volume {
    min-height: 270px;
  }
  .bt-grid > .bt-library {
    min-height: 300px;
  }
}
</style>
