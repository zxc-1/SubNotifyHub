// features/config/components/native/useNativeNotify.ts —— 通知器面板的原生卡片（设计 6.6「通知器」）
// 状态读 GET /config-tools/notifications/status（application/usecases/media_workflows/config_tools.py：
// 看集成设置的 NOTIFIER_TYPES、TG_BOT_TOKEN、TG_CHAT_ID、NOTIFIER_DRY_RUN，不发任何东西）；
// 只有 Telegram 有送达回执，别的渠道原生通知不发（能力表的 unsupported_channels）。
// 测试推送 202 只是受理（进了投递队列），每 2 秒查一次 GET /deliveries/{event_id}，到终态就停，
// 最多查 15 次；没查到结果就请用户去「任务 → 投递记录」看。
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { codeTitle, errorLine } from '@/api/media/errors'
import { useMediaIntegrationsApi } from '@/api/media/integrations'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { deliveryStateLabel } from '@/features/tasks/taskView'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type {
  DeliveryView,
  NotificationFeatureView,
  NotificationStatus,
  NotificationTestResult,
} from '@/types/media'

export const POLL_MS = 2000
export const MAX_POLLS = 15

type State = NotificationStatus['telegram']['state']

const STATES: Record<State, { badge: string; tone: 'ok' | 'warn' | 'idle'; note: string }> = {
  ready: {
    badge: '能发',
    tone: 'ok',
    note: '原生媒体后端的通知（订阅、STRM、Emby 入库等）通过 Telegram Bot 发到「Telegram Bot」里配的收件人。',
  },
  dry_run: {
    badge: '演练模式',
    tone: 'warn',
    note: '通知处在演练模式：只记日志，不会真的发出去。要真发，先关掉上面的演练模式。',
  },
  unconfigured: {
    badge: '没配 Bot',
    tone: 'warn',
    note: '还没配 Telegram Bot 的 Token 和收件 Chat ID，原生通知发不出去。先在「Telegram Bot」里配好。',
  },
  disabled: {
    badge: '没开 Telegram',
    tone: 'idle',
    note: '通知渠道里没开 Telegram，原生通知不发。',
  },
}

export function notifyStatus(status: NotificationStatus) {
  return STATES[status.telegram.state] ?? { badge: status.telegram.state, tone: 'idle', note: '' }
}

export interface TestOutcome {
  /** waiting：已受理在查；done：到了终态；timeout：查满次数还没结果 */
  phase: 'waiting' | 'done' | 'timeout'
  text: string
  tone: 'ok' | 'warn' | 'err' | 'idle'
}

export function deliveryOutcome(delivery: DeliveryView): TestOutcome {
  const label = deliveryStateLabel(delivery.state, delivery.kind)
  switch (delivery.state) {
    case 'sent':
      return { phase: 'done', text: '测试推送已送达', tone: 'ok' }
    case 'partial_success':
      return { phase: 'done', text: '测试推送部分送达：有的渠道没收到', tone: 'warn' }
    case 'skipped':
      return { phase: 'done', text: '没有实际发送（演练模式，或渠道没开）', tone: 'warn' }
    case 'unknown':
      return { phase: 'done', text: '发出去了，但没确认结果：到投递记录里核对', tone: 'warn' }
    case 'failed': {
      const error = delivery.error ?? {}
      const reason = error.message || (error.code ? (codeTitle(error.code) ?? error.code) : '')
      return { phase: 'done', text: `测试推送没发出去${reason ? `：${reason}` : ''}`, tone: 'err' }
    }
    default:
      return { phase: 'waiting', text: `已受理，${label}…`, tone: 'idle' }
  }
}

export function useNativeNotify() {
  const api = useMediaIntegrationsApi()
  const caps = useMediaCapabilities()

  const status = shallowRef<NotificationStatus | null>(null)
  const loading = ref(false)
  const loadError = shallowRef<unknown>(null)
  const sending = ref(false)
  const outcome = shallowRef<TestOutcome | null>(null)
  const sendError = ref<string | null>(null)
  const pending = shallowRef<WriteIntent<NotificationTestResult> | null>(null)
  let timer: number | null = null
  let disposed = false

  const view = computed(() => (status.value ? notifyStatus(status.value) : null))
  const feature = computed(() => caps.feature('notifications') as Partial<NotificationFeatureView>)
  const unsupported = computed(() => feature.value.unsupported_channels ?? [])
  const canTest = computed(() => {
    const state = status.value?.telegram.state
    return (state === 'ready' || state === 'dry_run') && !sending.value
  })

  async function load(): Promise<void> {
    loading.value = true
    loadError.value = null
    try {
      const [next] = await Promise.all([api.notificationStatus(), caps.load()])
      status.value = next
    } catch (err) {
      loadError.value = err
    } finally {
      loading.value = false
    }
  }

  function stop(): void {
    if (timer !== null) window.clearTimeout(timer)
    timer = null
  }

  function schedule(eventId: string, left: number): void {
    stop()
    if (left <= 0) {
      outcome.value = {
        phase: 'timeout',
        text: '还在发送，稍后到「任务 → 投递记录」里看结果',
        tone: 'idle',
      }
      return
    }
    timer = window.setTimeout(() => void poll(eventId, left - 1), POLL_MS)
  }

  async function poll(eventId: string, left: number): Promise<void> {
    timer = null
    if (disposed) return
    try {
      const next = deliveryOutcome(await api.delivery(eventId))
      if (disposed) return
      outcome.value = next
      if (next.phase === 'done') return
    } catch {
      // 一次没读到不算失败，接着查
    }
    schedule(eventId, left)
  }

  async function send(intent: WriteIntent<NotificationTestResult>): Promise<void> {
    stop()
    sending.value = true
    sendError.value = null
    try {
      const receipt = await api.send(intent)
      pending.value = null
      outcome.value = { phase: 'waiting', text: '已受理，正在发…', tone: 'idle' }
      schedule(receipt.event_id, MAX_POLLS)
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = intent
        return
      }
      pending.value = null
      sendError.value = errorLine(err)
    } finally {
      sending.value = false
    }
  }

  async function test(): Promise<void> {
    if (canTest.value) await send(api.notificationTestIntent())
  }

  async function resend(): Promise<void> {
    if (pending.value) await send(pending.value)
  }

  function dismiss(): void {
    if (pending.value) forgetPending(pending.value.key)
    pending.value = null
  }

  onBeforeUnmount(() => {
    disposed = true
    stop()
  })

  return {
    status,
    view,
    unsupported,
    loading,
    loadError,
    sending,
    outcome,
    sendError,
    pending,
    canTest,
    load,
    test,
    resend,
    dismiss,
  }
}
