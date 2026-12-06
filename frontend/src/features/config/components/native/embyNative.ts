// features/config/components/native/embyNative.ts —— Emby 原生卡片的显示规则（设计 6.6「Emby」）
// 后端：application/usecases/media_workflows/emby_servers.py。地址和 Key 只用集成设置里的
// EMBY_BASE_URL / EMBY_API_KEY，这里只有行为设置。推送怎么走（api/webhook.py 的 _route_native_emby）：
// 没保存过时照旧走原来的通知；保存过以后由这里决定，停用时推送一律忽略（不发通知、不同步删除），
// 开着时只对勾选的事件发通知。合并窗口是同一部剧多集「新入库」合成一条通知前等的秒数，0 是不合并
// （notifier/notifiers/aggregator.py）。
import { codeTitle } from '@/api/media/errors'
import type { EmbyServerChanges } from '@/api/media/integrations'
import type { EmbyEvent, EmbyServerView } from '@/types/media'

/** 后端的顺序（services/media_workflows/emby_remote.py 的 EmbyEvent），中文同 LABELS */
export const EMBY_EVENTS: ReadonlyArray<{ value: EmbyEvent; label: string }> = [
  { value: 'library.new', label: '新入库' },
  { value: 'playback.start', label: '开始播放' },
  { value: 'playback.stop', label: '停止播放' },
  { value: 'playback.pause', label: '暂停播放' },
  { value: 'item.rate', label: '评分' },
  { value: 'user.authenticated', label: '登录成功' },
  { value: 'user.authenticationfailed', label: '登录失败' },
]
/** 打开合并时先填的秒数（后端默认值） */
export const MERGE_DEFAULT_SECONDS = 15
const MAX_SECONDS = 3600
const MAX_NAME = 200

export interface EmbyDraft {
  name: string
  enabled: boolean
  notifications: boolean
  events: EmbyEvent[]
  merge: boolean
  /** 输入框里的原样文字，校验通过才换成数字 */
  seconds: string
  delete_strm: boolean
  delete_cloud: boolean
}

export type EmbyErrors = Partial<Record<'name' | 'seconds', string>>

export function embyDraftOf(view: EmbyServerView): EmbyDraft {
  return {
    name: view.name,
    enabled: view.enabled,
    notifications: view.notifications,
    events: [...view.events],
    merge: view.aggregate_seconds > 0,
    seconds: String(view.aggregate_seconds > 0 ? view.aggregate_seconds : MERGE_DEFAULT_SECONDS),
    delete_strm: view.delete_strm,
    delete_cloud: view.delete_cloud,
  }
}

const ordered = (events: readonly EmbyEvent[]) =>
  EMBY_EVENTS.map((e) => e.value).filter((v) => events.includes(v))

/** 只交改过的字段；校验没过的草稿不要交（调用方先看 validateEmby） */
export function embyChanges(view: EmbyServerView, draft: EmbyDraft): EmbyServerChanges {
  const out: EmbyServerChanges = {}
  const name = draft.name.trim()
  if (name !== view.name) out.name = name
  if (draft.enabled !== view.enabled) out.enabled = draft.enabled
  if (draft.notifications !== view.notifications) out.notifications = draft.notifications
  const events = ordered(draft.events)
  if (events.join() !== ordered(view.events).join()) out.events = events
  const seconds = draft.merge ? Number(draft.seconds) : 0
  if (seconds !== view.aggregate_seconds) out.aggregate_seconds = seconds
  if (draft.delete_strm !== view.delete_strm) out.delete_strm = draft.delete_strm
  if (draft.delete_cloud !== view.delete_cloud) out.delete_cloud = draft.delete_cloud
  return out
}

export function validateEmby(draft: EmbyDraft): EmbyErrors {
  const errors: EmbyErrors = {}
  const name = draft.name.trim()
  if (!name) errors.name = '要填一个名字，通知里会写它'
  else if (name.length > MAX_NAME) errors.name = `最多 ${MAX_NAME} 个字`
  if (draft.merge) {
    const text = draft.seconds.trim()
    const n = Number(text)
    if (!/^\d+$/.test(text) || n < 1 || n > MAX_SECONDS) {
      errors.seconds = `填 1 到 ${MAX_SECONDS} 之间的整数秒`
    }
  }
  return errors
}

export interface EmbyStatusView {
  badge: string
  tone: 'ok' | 'warn' | 'idle'
  note: string
}

export function embyStatus(view: EmbyServerView): EmbyStatusView {
  if (!view.configured) {
    return {
      badge: '没配 Emby',
      tone: 'warn',
      note: '先在上面填好 Emby 地址和 API Key 并保存，这里才能保存。',
    }
  }
  if (view.server_id === null) {
    return {
      badge: '没接管',
      tone: 'idle',
      note: '还没保存过：Emby 的推送照旧走现在的通知。保存一次以后改由这里决定：开着时按下面勾的事件发通知，停用时推送一律忽略。',
    }
  }
  if (view.enabled) {
    return {
      badge: '已接管',
      tone: 'ok',
      note: 'Emby 的推送由原生后端处理：按下面勾的事件发通知，删除事件按「同步删除」处理。',
    }
  }
  return {
    badge: '已停用',
    tone: 'warn',
    note: '停用中：Emby 的推送一律忽略，不发通知，也不同步删除。',
  }
}

function ago(ms: number, now: number): string {
  const sec = Math.max(0, Math.floor((now - ms) / 1000))
  if (sec < 60) return '刚刚'
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min} 分钟前`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr} 小时前`
  return `${Math.floor(hr / 24)} 天前`
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v)

const failure = (code: string) => codeTitle(code) ?? code

export interface SyncSummary {
  text: string
  tone: 'ok' | 'err' | 'idle'
}

/**
 * /health 的 emby_sync（runtime.py 的 sync_emby_once，每 5 分钟一次）：
 * {active, last_tick_at, error_code, results:[{server_id, scanned, observed} | {server_id, error_code}]}；
 * 没开同步删除时 results 是空的（sync_enabled_items 直接跳过）。
 */
export function syncSummary(raw: unknown, serverId: string | null, now: number): SyncSummary {
  if (!isRecord(raw) || typeof raw.last_tick_at !== 'string')
    return { text: '还没同步过', tone: 'idle' }
  const at = Date.parse(raw.last_tick_at)
  const when = Number.isFinite(at) ? ago(at, now) : raw.last_tick_at
  if (typeof raw.error_code === 'string' && raw.error_code)
    return { text: `${when}同步失败：${failure(raw.error_code)}`, tone: 'err' }
  const results = Array.isArray(raw.results) ? raw.results.filter(isRecord) : []
  const mine = results.find((r) => r.server_id === serverId) ?? results[0]
  if (!mine) return { text: '没开同步删除，定时同步跳过了', tone: 'idle' }
  if (typeof mine.error_code === 'string' && mine.error_code)
    return { text: `${when}同步失败：${failure(mine.error_code)}`, tone: 'err' }
  return {
    text: `${when}：读了 ${Number(mine.scanned ?? 0)} 个条目，对上 ${Number(mine.observed ?? 0)} 个本项目生成的 STRM`,
    tone: 'ok',
  }
}
