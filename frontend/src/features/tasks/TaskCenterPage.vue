<script setup lang="ts">
// features/tasks/TaskCenterPage.vue —— 任务中心·调度台（设计 6.1）
// 从上到下按「要不要我管」排：调度条、需要处理、进行中（媒体 / 秒传 / 去重）、排队、历史。
// 原生媒体后端不可用时整页说明原因；能力表确认可用后开始订阅事件流，离开页面时停掉。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import type { QueuePatch } from '@/api/media/system'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { useToast } from '@/composables/useToast'
import MediaShell from '@/features/media/components/MediaShell.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { toastReceipt, type ReceiptAction } from '@/features/media/receipt'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type { JobView, ReceiptView } from '@/types/media'
import ExternalTaskCard from './components/ExternalTaskCard.vue'
import HistoryTable from './components/HistoryTable.vue'
import JobCard from './components/JobCard.vue'
import JobDrawer from './components/JobDrawer.vue'
import NativeUnavailable from './components/NativeUnavailable.vue'
import QueueList from './components/QueueList.vue'
import SchedulerBar from './components/SchedulerBar.vue'
import { useTasksStore, type ExternalTask } from './store'
import { cancelConfirm, type CardAction } from './taskView'
import { ZOMBIE_STALE_MINUTES } from './writeKeys'
import './tasks.css'

const caps = useMediaCapabilities()
const store = useTasksStore()
const toast = useToast()
const { confirm } = useConfirm()
const { prompt } = usePrompt()

const route = useRoute()
const router = useRouter()
// 打开的详情记在地址的 ?job= 上：回执提示的「查看任务」、别的页面跳过来、刷新页面都能直接打开
const selectedJob = computed(() => {
  const id = route.query.job
  return typeof id === 'string' && id ? id : null
})
function openJob(jobId: string): void {
  void router.replace({ query: { ...route.query, job: jobId } })
}
function closeJob(): void {
  const query = { ...route.query }
  delete query.job
  void router.replace({ query })
}
const busy = ref(new Set<string>())
const queueBusy = ref(false)

onMounted(() => void caps.load())
watch(
  () => caps.available,
  (available) => {
    if (available) void store.start()
    else store.stop()
  },
  { immediate: true },
)
onBeforeUnmount(() => store.stop())

const attentionCount = computed(
  () => store.lanes.attention.length + store.lanes.attentionExternal.length,
)
const runningCount = computed(
  () => store.lanes.running.length + store.lanes.rapid.length + store.lanes.dedup.length,
)
const queueIntent = computed(() => {
  const intent = store.intentFor('queue', 'board')
  return intent?.state === 'unknown' ? intent : null
})

function reportError(label: string, err: unknown): void {
  if (err instanceof WriteOutcomeUnknownError)
    toast.warn(`${label}：没收到结果，核对后再试（再试会用同一个请求，不会重复执行）`)
  else toast.error(`${label}失败：${describeMediaError(err).message}`)
}

async function perform(label: string, id: string, action: () => Promise<unknown>): Promise<void> {
  busy.value.add(id)
  try {
    await action()
    toast.success(`${label}：已提交`)
  } catch (err) {
    reportError(label, err)
  } finally {
    busy.value.delete(id)
  }
}

/** 媒体任务的动作返回 202 回执：按回执说受理了什么，带「查看任务」 */
async function performJob(
  label: string,
  kind: ReceiptAction,
  job: JobView,
  action: () => Promise<ReceiptView>,
): Promise<void> {
  busy.value.add(job.job_id)
  try {
    toastReceipt(toast, label, kind, await action(), openJob)
  } catch (err) {
    reportError(label, err)
  } finally {
    busy.value.delete(job.job_id)
  }
}

function open(job: JobView): void {
  openJob(job.job_id)
}

async function askReason(): Promise<string | null> {
  const reason = await prompt({
    title: '确认后继续',
    message: '写一句为什么可以继续，会记进任务事件。',
    placeholder: '例如：已人工核对文件',
    okText: '继续',
  })
  return reason?.trim() || null
}

async function onAct(job: JobView, action: CardAction): Promise<void> {
  if (action === 'retry') return performJob('重试任务', 'retry', job, () => store.retry(job))
  if (action === 'cancel') {
    if (await confirm(cancelConfirm(job)))
      await performJob('取消任务', 'cancel', job, () => store.cancel(job))
    return
  }
  if (action === 'resume') {
    const reason = await askReason()
    if (reason) await performJob('恢复任务', 'resume', job, () => store.resume(job, reason))
    return
  }
  open(job)
}

function onExternalRetry(task: ExternalTask): Promise<void> {
  const label = task.engine === 'rapid' ? '重试秒传' : '重新扫描'
  return perform(label, task.task_id, () => store.externalAction(task.engine, task, 'retry'))
}

async function onExternalCancel(task: ExternalTask): Promise<void> {
  if (!(await confirm(cancelConfirm(task)))) return
  const label = task.engine === 'rapid' ? '取消秒传' : '取消扫描'
  await perform(label, task.task_id, () => store.externalAction(task.engine, task, 'cancel'))
}

function onPriority(job: JobView, priority: number): Promise<void> {
  return performJob('调整优先级', 'priority', job, () => store.setPriority(job, priority))
}

function queueDone(patch: QueuePatch): string {
  if (patch.paused !== undefined) return patch.paused ? '已暂停领取新任务' : '已恢复领取新任务'
  return patch.scheduler_paused ? '已暂停定时任务' : '已恢复定时任务'
}

async function onSetQueue(patch: QueuePatch): Promise<void> {
  queueBusy.value = true
  try {
    await store.setQueue(patch)
    toast.success(queueDone(patch))
  } catch (err) {
    reportError('切换暂停', err)
  } finally {
    queueBusy.value = false
  }
}

async function resendQueue(): Promise<void> {
  queueBusy.value = true
  try {
    await store.resendIntent('queue', 'board')
    toast.success('已重新发送')
  } catch (err) {
    reportError('重新发送', err)
  } finally {
    queueBusy.value = false
  }
}

async function onCleanup(): Promise<void> {
  const ok = await confirm({
    title: '清理僵尸任务？',
    message: `回收超过 ${ZOMBIE_STALE_MINUTES} 分钟没有续租的任务（一次最多 100 个）。它们会按各自状态重新排队或转入核实，任务记录不会删除。`,
    okText: '回收',
  })
  if (!ok) return
  queueBusy.value = true
  try {
    const result = await store.cleanupZombies(ZOMBIE_STALE_MINUTES)
    toast.success(
      result.has_more
        ? `回收了 ${result.cleaned_count} 个任务，还有更多，可以再点一次`
        : `回收了 ${result.cleaned_count} 个任务`,
    )
  } catch (err) {
    reportError('清理僵尸任务', err)
  } finally {
    queueBusy.value = false
  }
}
</script>

<template>
  <main class="m-page tc-page">
    <div class="m-page-inner">
      <MediaShell :live="{ tasks: runningCount > 0 }">
        <template v-if="caps.available" #actions>
          <button
            type="button"
            class="m-btn m-btn-glass"
            data-test="board-refresh"
            :disabled="store.loading"
            @click="store.loadBoard()"
          >
            <Icon name="refresh" :size="15" />刷新
          </button>
        </template>
      </MediaShell>

      <NativeUnavailable v-if="caps.status === 'unavailable'" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <template v-else>
        <p
          v-if="store.streamState.degraded"
          class="tc-degraded"
          data-test="stream-degraded"
          role="status"
        >
          实时更新连不上，进行中的任务改为每 2 秒刷新一次。
        </p>
        <UnknownOutcome
          v-if="queueIntent"
          :description="queueIntent.description"
          can-resend
          :busy="queueBusy"
          @resend="resendQueue"
          @dismiss="store.dismissIntent('queue', 'board')"
        />
        <SchedulerBar
          :health="store.health"
          :error="store.healthError"
          :busy="queueBusy"
          :now="store.now"
          :capacity="store.capacity"
          @set-queue="onSetQueue"
          @cleanup="onCleanup"
        />

        <ErrorCard
          v-if="store.error"
          title="调度台没读到"
          :message="describeMediaError(store.error).message"
          :retry="() => void store.start()"
        />
        <LoadingCard v-if="store.loading && !store.loaded" message="正在读取任务…" />
        <template v-if="store.loaded">
          <section class="tc-section" data-section="attention">
            <h2 class="m-section-title">
              需要处理<span class="m-count m-num">{{ attentionCount }}</span>
            </h2>
            <div v-if="attentionCount > 0" class="tc-grid">
              <JobCard
                v-for="job in store.lanes.attention"
                :key="job.job_id"
                :job="job"
                mode="attention"
                :busy="busy.has(job.job_id)"
                :now="store.now"
                @open="open"
                @act="onAct"
              />
              <ExternalTaskCard
                v-for="task in store.lanes.attentionExternal"
                :key="`${task.engine}:${task.task_id}`"
                :task="task"
                :busy="busy.has(task.task_id)"
                @retry="onExternalRetry"
              />
            </div>
            <p v-else class="tc-empty m-card">没有需要处理的任务</p>
          </section>

          <section class="tc-section" data-section="running">
            <h2 class="m-section-title">
              进行中<span class="m-count m-num">{{ runningCount }}</span>
            </h2>
            <div class="tc-lanes">
              <div class="tc-lane" data-lane="media">
                <h3 class="tc-lane-title">媒体</h3>
                <JobCard
                  v-for="job in store.lanes.running"
                  :key="job.job_id"
                  :job="job"
                  mode="running"
                  :busy="busy.has(job.job_id)"
                  :now="store.now"
                  @open="open"
                  @act="onAct"
                />
                <p v-if="store.lanes.running.length === 0" class="tc-lane-empty">
                  没有进行中的任务
                </p>
              </div>
              <div class="tc-lane" data-lane="rapid">
                <h3 class="tc-lane-title">秒传</h3>
                <ExternalTaskCard
                  v-for="task in store.lanes.rapid"
                  :key="task.task_id"
                  :task="task"
                  :busy="busy.has(task.task_id)"
                  @cancel="onExternalCancel"
                />
                <p v-if="store.engines.rapid.available === false" class="tc-lane-empty">
                  秒传引擎暂时不可用
                </p>
                <p v-else-if="store.lanes.rapid.length === 0" class="tc-lane-empty">
                  没有进行中的转存
                </p>
              </div>
              <div class="tc-lane" data-lane="dedup">
                <h3 class="tc-lane-title">去重</h3>
                <ExternalTaskCard
                  v-for="task in store.lanes.dedup"
                  :key="task.task_id"
                  :task="task"
                  :busy="busy.has(task.task_id)"
                  @cancel="onExternalCancel"
                />
                <p v-if="store.engines.dedup.available === false" class="tc-lane-empty">
                  去重引擎暂时不可用
                </p>
                <p v-else-if="store.lanes.dedup.length === 0" class="tc-lane-empty">
                  没有进行中的扫描
                </p>
              </div>
            </div>
          </section>

          <section class="tc-section" data-section="queue">
            <h2 class="m-section-title">
              排队<span class="m-count m-num">{{ store.queued.length }}</span>
            </h2>
            <QueueList
              :queued="store.queued"
              :delayed="store.delayed"
              :busy="busy"
              :now="store.now"
              :paused="store.health?.queue_paused === true"
              @open="open"
              @priority="onPriority"
            />
          </section>

          <section class="tc-section" data-section="history">
            <h2 class="m-section-title">历史</h2>
            <HistoryTable :refresh-key="store.finishedTick" :now="store.now" @open="openJob" />
          </section>
        </template>
      </template>
    </div>
    <JobDrawer :job-id="selectedJob" :now="store.now" @close="closeJob" />
  </main>
</template>
