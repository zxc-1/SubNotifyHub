<script setup lang="ts">
// features/tasks/components/JobDrawer.vue —— 任务详情抽屉（设计 6.1）
// 打开时 GET /jobs/{id} 拿完整详情（步骤、回执）；调度台上这个任务的 revision 变大、或者它结束
// 移出调度台时重读，状态变了连事件时间线一起重读。
// 动作按钮全看后端的 actions；「确认后继续」要填原因；结果未知的动作可以原样重发或标记已核对。
import { computed, ref, watch } from 'vue'
import Drawer from '@/components/Drawer.vue'
import { AbortError } from '@/api/errors'
import { cooldownHint, cooldownLeft, cooldownText } from '@/api/media/cooldown'
import { describeMediaError } from '@/api/media/errors'
import { useCursorList } from '@/api/media/pagination'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { useToast } from '@/composables/useToast'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import ResultStrip from '@/features/media/components/ResultStrip.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { toastReceipt, type ReceiptAction } from '@/features/media/receipt'
import {
  jobProgressText,
  jobState,
  jobTitle,
  kindLabel,
  stepState,
  type StepStateView,
} from '@/features/media/jobPresentation'
import type { DeliverySummary, EventView, JobView, ReceiptView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { useTasksApi } from '../api'
import { useTasksStore, type JobAction } from '../store'
import {
  cancelConfirm,
  deliveryKindLabel,
  deliveryStateLabel,
  durationsText,
  errorText,
  operationStateLabel,
  originLabel,
  priorityOptions,
} from '../taskView'
import { writeKey } from '../writeKeys'

const props = defineProps<{ jobId: string | null; now: number }>()
const emit = defineEmits<{ close: [] }>()

const net = useTasksApi()
const store = useTasksStore()
const { prompt } = usePrompt()
const { confirm } = useConfirm()
const toast = useToast()

const job = ref<JobView | null>(null)
const loadError = ref<unknown>(null)
const busy = ref(false)
let controller: AbortController | null = null

async function load(id: string): Promise<void> {
  controller?.abort('superseded')
  const own = new AbortController()
  controller = own
  try {
    const fresh = await net.job(id, own.signal)
    if (controller !== own) return
    const previous = job.value
    job.value = fresh
    loadError.value = null
    // 状态变了（事件推来的、或者刚点的动作）：事件时间线从头重读；只是进度变了不重读
    if (previous?.job_id === fresh.job_id && previous.state !== fresh.state)
      void resetEvents({ jobId: id, level: level.value })
  } catch (err) {
    if (controller !== own || err instanceof AbortError) return
    loadError.value = err
  }
}

type Level = '' | 'INFO' | 'WARNING' | 'ERROR'
const level = ref<Level>('')
const {
  items: eventItems,
  hasMore: eventsMore,
  loading: eventsLoading,
  loaded: eventsLoaded,
  total: eventsTotal,
  error: eventsError,
  reset: resetEvents,
  loadMore: moreEvents,
} = useCursorList<EventView, { jobId: string; level: Level }>(
  (params, cursor, signal) =>
    net.jobEvents(
      params.jobId,
      {
        after_event_id: cursor === null ? undefined : Number(cursor),
        limit: 50,
        level: params.level || undefined,
      },
      signal,
    ),
  { jobId: '', level: '' },
)

watch(
  () => props.jobId,
  (id) => {
    job.value = null
    loadError.value = null
    if (!id) {
      controller?.abort('closed')
      return
    }
    void load(id)
    void resetEvents({ jobId: id, level: level.value })
  },
  { immediate: true },
)
watch(level, (value) => {
  if (props.jobId) void resetEvents({ jobId: props.jobId, level: value })
})
// 事件流把调度台上的这个任务推到了更新的版本：详情跟着重读。完成、已取消的任务不留在调度台上，
// 等不到更大的版本，所以从调度台上移走时也重读一次（null：不在调度台上）
watch(
  () => (props.jobId ? (store.findJob(props.jobId)?.revision ?? null) : undefined),
  (revision, previous) => {
    const id = props.jobId
    if (!id || !job.value) return
    const left = revision === null && typeof previous === 'number'
    if (left || (typeof revision === 'number' && revision > job.value.revision)) void load(id)
  },
)

const title = computed(() => (job.value ? jobTitle(job.value) : '任务详情'))
const errorMessage = computed(() => (job.value ? errorText(job.value.error) : null))
// 列表视图不带 progress，调度台卡片要等事件推送；详情是唯一一定带进度的地方
const progressLine = computed(() => {
  const current = job.value
  if (!current) return null
  const phase = current.progress?.phase
  const parts = [
    typeof phase === 'string' && phase ? `阶段 ${phase}` : null,
    jobProgressText(current),
  ].filter((part): part is string => part !== null)
  return parts.length > 0 ? parts.join(' · ') : null
})
const eventsEmpty = computed(
  () =>
    eventsLoaded.value &&
    !eventsLoading.value &&
    !eventsError.value &&
    eventItems.value.length === 0,
)
// 被限流（429）的动作按 Retry-After 倒计时，到点才能再点；键和 store 发请求用的是同一套
function cooldown(action: JobAction): number {
  return job.value ? cooldownLeft(writeKey.job(action, job.value.job_id)) : 0
}
const deliveryCooldown = (d: { event_id: string }) => cooldownLeft(writeKey.delivery(d.event_id))

const hasActions = computed(() => {
  const a = job.value?.actions
  return Boolean(a && (a.cancel || a.retry || a.resume || a.reprioritize))
})

/**
 * 做完（不管成败）都重读详情，界面以服务端为准。
 * 任务动作（kind）按 202 回执说受理了什么；已经在这个任务的详情里，提示不带「查看任务」。
 */
async function run(
  label: string,
  action: () => Promise<unknown>,
  kind?: ReceiptAction,
): Promise<void> {
  if (!job.value || busy.value) return
  busy.value = true
  try {
    const result = await action()
    if (kind && isReceipt(result)) toastReceipt(toast, label, kind, result)
    else toast.success(`${label}：已提交`)
  } catch (err) {
    if (err instanceof WriteOutcomeUnknownError) toast.warn(`${label}：没收到结果，请核对后再试`)
    else if (!(err instanceof AbortError))
      toast.error(`${label}失败：${describeMediaError(err).message}`)
  } finally {
    busy.value = false
    if (props.jobId) await load(props.jobId)
  }
}

const withJob = (fn: (current: JobView) => Promise<unknown>) => () => fn(job.value as JobView)

function isReceipt(value: unknown): value is ReceiptView {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as ReceiptView).job_id === 'string' &&
    typeof (value as ReceiptView).state === 'string'
  )
}

async function doCancel(): Promise<void> {
  const current = job.value
  if (!current || !(await confirm(cancelConfirm(current)))) return
  await run('取消任务', () => store.cancel(current), 'cancel')
}
const doRetry = () =>
  run(
    '重试任务',
    withJob((j) => store.retry(j)),
    'retry',
  )

async function doResume(): Promise<void> {
  const current = job.value
  if (!current) return
  const reason = await prompt({
    title: '确认后继续',
    message: '写一句为什么可以继续，会记进任务事件。',
    placeholder: '例如：已人工核对文件',
    okText: '继续',
  })
  const text = reason?.trim()
  if (!text) return
  await run('恢复任务', () => store.resume(current, text), 'resume')
}

function onPriority(event: Event): void {
  const current = job.value
  const value = Number((event.target as HTMLSelectElement).value)
  if (!current || !Number.isInteger(value) || value === current.priority) return
  void run('调整优先级', () => store.setPriority(current, value), 'priority')
}

type Delivery = DeliverySummary & { kind: 'emby.refresh' | 'notify' }
const deliveries = computed<Delivery[]>(() => {
  const post = job.value?.postprocess
  if (!post) return []
  return [
    ...post.emby_refresh.map((d) => ({ ...d, kind: 'emby.refresh' as const })),
    ...post.notify.map((d) => ({ ...d, kind: 'notify' as const })),
  ]
})

function countsText(d: Delivery): string {
  return Object.entries(d.counts)
    .map(([state, n]) => `${deliveryStateLabel(state, d.kind)} ${n}`)
    .join(' · ')
}

function retryDelivery(d: Delivery): Promise<void> {
  const label = deliveryKindLabel(d.kind)
  return run(`重发${label}`, () =>
    store.retryDelivery({ event_id: d.event_id, revision: d.revision, job_id: props.jobId }, label),
  )
}

const ACTIONS: readonly JobAction[] = ['cancel', 'retry', 'resume', 'priority']
const pendingAction = computed(() => {
  const id = props.jobId
  if (!id) return null
  for (const action of ACTIONS) {
    const intent = store.intentFor(action, id)
    if (intent?.state === 'unknown') return { action, description: intent.description }
  }
  return null
})

function resend(): void {
  const pending = pendingAction.value
  const id = props.jobId
  if (pending && id)
    void run('重新发送', () => store.resendIntent(pending.action, id), pending.action)
}

function dismiss(): void {
  const pending = pendingAction.value
  if (pending && props.jobId) store.dismissIntent(pending.action, props.jobId)
}

interface StepRow {
  key: string
  state: string
  view: StepStateView
  progress: string | null
  error: string | null
}
const steps = computed<StepRow[]>(() =>
  (job.value?.steps ?? []).map((step) => {
    const processed = typeof step.processed === 'number' ? step.processed : null
    const total = typeof step.total === 'number' ? step.total : null
    const error = step.error as { code?: unknown } | null | undefined
    const state = String(step.state ?? '')
    return {
      key: String(step.key ?? ''),
      state,
      view: stepState(state),
      progress:
        processed === null ? null : total === null ? `${processed}` : `${processed} / ${total}`,
      error: typeof error?.code === 'string' ? error.code : null,
    }
  }),
)

// 部分完成要同时列出完成和没完成的（API 规格 §5）；后端只给到步骤粒度，就按步骤分组。
// 结果待核实的步骤可能已经做完，单独一组，不算进「没完成」。
type StepGroup = 'done' | 'failed' | 'unknown' | 'skipped'
const STEP_GROUP_LABELS: Record<StepGroup, string> = {
  done: '已完成',
  failed: '没完成',
  unknown: '待核实',
  skipped: '已跳过',
}
const STEP_GROUPS: Record<string, StepGroup> = {
  confirmed: 'done',
  unknown: 'unknown',
  skipped: 'skipped',
}
const partialGroups = computed(() => {
  if (job.value?.state !== 'partial_success') return null
  const groups: Record<StepGroup, StepRow[]> = { done: [], failed: [], unknown: [], skipped: [] }
  for (const step of steps.value) groups[STEP_GROUPS[step.state] ?? 'failed'].push(step)
  return (Object.keys(groups) as StepGroup[])
    .filter((key) => groups[key].length > 0)
    .map((key) => ({ key, label: STEP_GROUP_LABELS[key], steps: groups[key] }))
})

const EVENT_LABELS: Record<string, string> = {
  'job.created': '任务创建',
  'job.updated': '任务更新',
  'job.finished': '任务结束',
  'delivery.updated': '投递更新',
  'operation.updated': '操作更新',
  'log.recorded': '日志',
}

function eventText(e: EventView): string {
  const message = e.payload?.message
  if (typeof message === 'string' && message) return message
  const label = EVENT_LABELS[e.event_type] ?? e.event_type
  const state = e.payload?.state
  return typeof state === 'string' ? `${label}：${eventStateLabel(e.event_type, state)}` : label
}

/** 操作、投递事件带的是各自的状态，不是任务状态；投递事件不带渠道，sent 统一写「已发送」 */
function eventStateLabel(eventType: string, state: string): string {
  if (eventType === 'operation.updated') return operationStateLabel(state)
  if (eventType === 'delivery.updated') return deliveryStateLabel(state, '')
  return jobState(state).label
}

const copied = ref(false)
async function copyTrace(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    copied.value = true
    window.setTimeout(() => (copied.value = false), 1500)
  } catch (err) {
    console.warn('[tasks] 复制 trace_id 失败：', err)
    toast.error('复制失败，请手动选中复制')
  }
}
</script>

<template>
  <Drawer :open="jobId !== null" :title="title" width="640px" @close="emit('close')">
    <div v-if="job" class="jd">
      <p class="jd-meta">
        <JobStatus :state="job.state" />
        <span>{{ kindLabel(job.kind) }}</span>
        <span>第 {{ job.attempt_no }} 次执行</span>
        <span
          data-test="job-duration"
          title="执行：实际占用执行槽的时间，超时按它算；总计：从创建算起，含排队等待"
          >{{ durationsText(job.active_duration_ms, job.wall_duration_ms) }}</span
        >
        <span v-if="progressLine" class="m-num" data-test="job-progress">{{ progressLine }}</span>
      </p>

      <UnknownOutcome
        v-if="pendingAction"
        :description="pendingAction.description"
        can-resend
        :busy="busy"
        @resend="resend"
        @dismiss="dismiss"
      />
      <p v-if="errorMessage" class="jd-error" role="alert">{{ errorMessage }}</p>

      <div v-if="hasActions" class="jd-actions">
        <button
          v-if="job.actions.cancel"
          type="button"
          class="m-btn m-btn-sm m-btn-glass"
          data-job-action="cancel"
          :disabled="busy || cooldown('cancel') > 0"
          @click="doCancel"
        >
          {{ cooldownText('取消任务', cooldown('cancel')) }}
        </button>
        <button
          v-if="job.actions.retry"
          type="button"
          class="m-btn m-btn-sm m-btn-primary"
          data-job-action="retry"
          :disabled="busy || cooldown('retry') > 0"
          @click="doRetry"
        >
          {{ cooldownText('重试', cooldown('retry')) }}
        </button>
        <button
          v-if="job.actions.resume"
          type="button"
          class="m-btn m-btn-sm m-btn-primary"
          data-job-action="resume"
          :disabled="busy || cooldown('resume') > 0"
          @click="doResume"
        >
          {{ cooldownText('确认后继续', cooldown('resume')) }}
        </button>
        <label v-if="job.actions.reprioritize" class="jd-priority">
          优先级
          <select
            class="m-select"
            data-job-action="priority"
            :value="job.priority"
            :disabled="busy || cooldown('priority') > 0"
            @change="onPriority"
          >
            <option v-for="p in priorityOptions(job.priority)" :key="p.value" :value="p.value">
              {{ p.label }}
            </option>
          </select>
          <span
            v-if="cooldown('priority') > 0"
            class="jd-cooldown m-num"
            data-test="priority-cooldown"
            >{{ cooldownHint(cooldown('priority')) }}</span
          >
        </label>
      </div>

      <ResultStrip :job="job" />

      <section v-if="partialGroups" class="jd-section jd-partial" data-test="partial-summary">
        <h4>完成情况</h4>
        <dl v-if="partialGroups.length > 0" class="jd-partial-groups">
          <div v-for="g in partialGroups" :key="g.key" :class="`is-${g.key}`" :data-group="g.key">
            <dt>{{ g.label }}</dt>
            <dd>
              <span v-for="step in g.steps" :key="step.key" class="jd-partial-step">
                {{ step.key }}
                <span v-if="step.progress" class="m-num">{{ step.progress }}</span>
                <code v-if="step.error" class="jd-code">{{ step.error }}</code>
              </span>
            </dd>
          </div>
        </dl>
        <p v-else class="jd-empty">
          这个任务没有逐项明细（后端只给了计数），按上面的结果条和计数核对。
        </p>
      </section>

      <section v-if="steps.length > 0" class="jd-section">
        <h4>步骤</h4>
        <ol class="jd-steps">
          <li v-for="step in steps" :key="step.key" :data-step="step.key">
            <span class="jd-step-key">{{ step.key }}</span>
            <JobStatus
              :state="step.state"
              :label="step.view.label"
              :tone="step.view.tone"
              :progress="step.progress"
            />
            <code v-if="step.error" class="jd-code">{{ step.error }}</code>
          </li>
        </ol>
      </section>

      <section class="jd-section">
        <h4>结果</h4>
        <dl class="jd-facts">
          <div>
            <dt>已核验文件</dt>
            <dd class="m-num">{{ job.effects.verified_files }}</dd>
          </div>
          <div>
            <dt>STRM</dt>
            <dd class="m-num">{{ job.effects.committed_artifacts }}</dd>
          </div>
          <div :class="{ 'is-warning': job.effects.unknown_operations > 0 }">
            <dt>待核实</dt>
            <dd class="m-num">{{ job.effects.unknown_operations }}</dd>
          </div>
        </dl>
      </section>

      <section v-if="deliveries.length > 0" class="jd-section">
        <h4>刷新和通知</h4>
        <ul class="jd-deliveries">
          <li v-for="d in deliveries" :key="d.event_id" :data-delivery="d.event_id">
            <span class="jd-delivery-kind">{{ deliveryKindLabel(d.kind) }}</span>
            <span class="jd-delivery-state" :class="`is-${d.state}`">
              {{ deliveryStateLabel(d.state, d.kind) }}
            </span>
            <span class="jd-delivery-counts m-num">{{ countsText(d) }}</span>
            <button
              v-if="d.actions.retry"
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-delivery-retry
              :disabled="busy || deliveryCooldown(d) > 0"
              @click="retryDelivery(d)"
            >
              {{ cooldownText('重发', deliveryCooldown(d)) }}
            </button>
          </li>
        </ul>
      </section>

      <section class="jd-section">
        <div class="jd-section-head">
          <h4>事件</h4>
          <select
            v-model="level"
            class="m-select jd-level"
            data-events-level
            aria-label="按级别筛选事件"
          >
            <option value="">全部级别</option>
            <option value="INFO">信息</option>
            <option value="WARNING">警告</option>
            <option value="ERROR">错误</option>
          </select>
        </div>
        <ErrorDetail v-if="eventsError" :error="eventsError" />
        <ol v-if="eventItems.length > 0" class="jd-events">
          <li v-for="e in eventItems" :key="e.event_id" :class="`is-${e.level.toLowerCase()}`">
            <time class="m-num" :datetime="e.created_at">{{ formatDateTime(e.created_at) }}</time>
            <span class="jd-event-text">{{ eventText(e) }}</span>
            <code v-if="e.code" class="jd-code">{{ e.code }}</code>
          </li>
        </ol>
        <p v-if="eventsEmpty" class="jd-empty" data-test="events-empty">
          {{ level ? '没有这个级别的事件' : '还没有事件' }}
        </p>
        <LoadMore
          v-if="eventItems.length > 0"
          :has-more="eventsMore"
          :loading="eventsLoading"
          :loaded="eventItems.length"
          :total="eventsTotal"
          @more="moreEvents"
        />
      </section>

      <section class="jd-section">
        <h4>上下文</h4>
        <dl class="jd-facts jd-context">
          <div>
            <dt>来源</dt>
            <dd>{{ originLabel(job.context.origin) }}</dd>
          </div>
          <div>
            <dt>操作人</dt>
            <dd>{{ job.context.actor_key }}</dd>
          </div>
          <div>
            <dt>创建时间</dt>
            <dd>{{ formatDateTime(job.created_at) }}</dd>
          </div>
          <div class="jd-trace">
            <dt>trace_id</dt>
            <dd>
              <code class="jd-code">{{ job.context.trace_id }}</code>
              <button
                type="button"
                class="m-btn m-btn-sm m-btn-ghost"
                @click="copyTrace(job.context.trace_id)"
              >
                {{ copied ? '已复制' : '复制' }}
              </button>
            </dd>
          </div>
        </dl>
      </section>
    </div>
    <ErrorDetail v-else-if="loadError" :error="loadError" />
    <p v-else class="jd-loading">正在读取任务详情…</p>
  </Drawer>
</template>

<style scoped>
.jd {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.jd-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.jd-error {
  margin: 0;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 10%, transparent);
  overflow-wrap: anywhere;
}
.jd-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.jd-priority {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.jd-cooldown {
  color: var(--state-warning);
}
.jd-section h4 {
  margin: 0 0 8px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-2);
}
.jd-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.jd-section-head h4 {
  margin: 0;
}
.jd-level {
  width: auto;
}
.jd-steps,
.jd-deliveries,
.jd-events {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.jd-steps li,
.jd-deliveries li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  font-size: var(--fs-sm);
}
.jd-step-key {
  min-width: 96px;
  color: var(--m-text-2);
}
.jd-delivery-kind {
  min-width: 72px;
  color: var(--m-text-2);
}
.jd-delivery-state.is-failed {
  color: var(--state-error);
}
.jd-delivery-state.is-unknown,
.jd-delivery-state.is-partial_success {
  color: var(--state-warning);
}
.jd-delivery-counts {
  color: var(--m-text-3);
}
.jd-facts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px 16px;
  margin: 0;
}
.jd-facts dt {
  font-size: 12px;
  color: var(--m-text-3);
}
.jd-facts dd {
  margin: 2px 0 0;
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.jd-facts .is-warning dd {
  color: var(--state-warning);
}
.jd-trace {
  grid-column: 1 / -1;
}
.jd-trace dd {
  display: flex;
  align-items: center;
  gap: 8px;
}
.jd-events li {
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: 10px;
  align-items: baseline;
  font-size: var(--fs-sm);
}
.jd-events time {
  color: var(--m-text-3);
  white-space: nowrap;
}
.jd-events .is-warning .jd-event-text {
  color: var(--state-warning);
}
.jd-events .is-error .jd-event-text {
  color: var(--state-error);
}
.jd-event-text {
  overflow-wrap: anywhere;
}
.jd-code {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--m-text-2);
}
.jd-loading {
  color: var(--m-text-3);
}
.jd-partial-groups {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
}
.jd-partial-groups > div {
  display: flex;
  gap: 12px;
  align-items: baseline;
}
.jd-partial-groups dt {
  min-width: 48px;
  font-size: 12px;
  color: var(--m-text-3);
}
.jd-partial-groups dd {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
}
.jd-partial-groups .is-done dt {
  color: var(--state-success);
}
.jd-partial-groups .is-failed dt {
  color: var(--state-error);
}
.jd-partial-groups .is-unknown dt {
  color: var(--state-warning);
}
.jd-partial-step {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
}
.jd-empty {
  margin: 0;
  padding: 12px 0 4px;
  text-align: center;
  font-size: 12px;
  color: var(--m-text-3);
}
</style>
