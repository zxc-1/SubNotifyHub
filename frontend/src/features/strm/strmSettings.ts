// features/strm/strmSettings.ts —— STRM 设置页的草稿（设计 6.3「设置」）
// 读写全局配置的 strm、playback 两块（PATCH /config 深合并，只交改过的字段）和 STRM 链接的参数名
// （GET / PUT /config-tools/strm-url-params，整张替换，和默认一样的后端会去掉，空对象是恢复默认）。
// 校验照后端：config.py 的 StrmConfig / PlaybackConfig（share_target_path 的分段规则、保留 1–365 天、
// 并发至少 1）、strm/url_parameters.py 的 validate_parameters（名字规则、不能重名、不能用授权字段）。
// 播放地址、播放方式、简洁文件名、最小文件只是新映射的默认值：已有的任务映射和生成配置保留自己的。
// 复制到哪个目录（copy_roots，按账号）这一期不做，按分享播放目录（share_target_path）走。
import type { MediaConfig, StrmUrlParameterView } from '@/types/media'
import { MIB } from '@/features/media/byteSize'
import { baseUrlProblem } from './taskDraft'

export type StrmConfig = NonNullable<MediaConfig['strm']>
export type PlaybackConfig = NonNullable<MediaConfig['playback']>
export type FormErrors = Record<string, string>

export interface StrmDraft {
  base_url: string
  play_mode: StrmConfig['play_mode']
  simple_naming: boolean
  /** null 是空着（等于 0，不限） */
  min_file_size_bytes: number | null
}

export interface PlaybackDraft {
  max_streams: number | null
  /** MiB/s；空着是不限（0） */
  bandwidth_mib: number | null
  concurrent_copy_enabled: boolean
  share_target_path: string
  /** 空字符串是没设（null） */
  share_output_root: string
  cleanup_enabled: boolean
  cleanup_cron: string
  copy_retention_days: number | null
}

export const PLAY_MODE_OPTIONS: ReadonlyArray<{
  value: StrmConfig['play_mode']
  label: string
  hint: string
}> = [
  { value: 'auto', label: '自动', hint: '能直接跳到网盘地址就跳（302），不能就由本机转发' },
  { value: 'redirect', label: '302 跳转', hint: '播放器直接从网盘下载，本机不走流量' },
  { value: 'proxy', label: '本机代理', hint: '都由本机转发，受下面的并发和带宽限制' },
]

// ---- STRM 默认值 ----
export function strmDraftOf(config: StrmConfig): StrmDraft {
  return {
    base_url: config.base_url ?? '',
    play_mode: config.play_mode,
    simple_naming: config.simple_naming,
    min_file_size_bytes: config.min_file_size_bytes || null,
  }
}

export function strmPatch(base: StrmConfig, draft: StrmDraft): Partial<StrmConfig> {
  const patch: Partial<StrmConfig> = {}
  const url = draft.base_url.trim()
  if (url !== (base.base_url ?? '')) patch.base_url = url
  if (draft.play_mode !== base.play_mode) patch.play_mode = draft.play_mode
  if (draft.simple_naming !== base.simple_naming) patch.simple_naming = draft.simple_naming
  const size = draft.min_file_size_bytes ?? 0
  if (size !== base.min_file_size_bytes) patch.min_file_size_bytes = size
  return patch
}

export function validateStrm(draft: StrmDraft): FormErrors {
  const errors: FormErrors = {}
  const url = draft.base_url.trim()
  const problem = url ? baseUrlProblem(url) : null
  if (problem) errors.base_url = problem
  return errors
}

/** 不拦保存、但要提醒的 */
export function strmWarnings(draft: StrmDraft): string[] {
  return draft.base_url.trim() ? [] : ['没有默认播放地址：新建 STRM 任务时每个都要自己填。']
}

// ---- 分享播放和并发 ----
export function playbackDraftOf(config: PlaybackConfig): PlaybackDraft {
  return {
    max_streams: config.max_streams,
    bandwidth_mib: config.max_total_bytes_per_second
      ? config.max_total_bytes_per_second / MIB
      : null,
    concurrent_copy_enabled: config.concurrent_copy_enabled,
    share_target_path: config.share_target_path,
    share_output_root: config.share_output_root ?? '',
    cleanup_enabled: config.cleanup_enabled,
    cleanup_cron: config.cleanup_cron,
    copy_retention_days: config.copy_retention_days,
  }
}

export function playbackPatch(base: PlaybackConfig, draft: PlaybackDraft): Partial<PlaybackConfig> {
  const patch: Partial<PlaybackConfig> = {}
  if (draft.max_streams !== base.max_streams && draft.max_streams !== null) {
    patch.max_streams = draft.max_streams
  }
  const rate = draft.bandwidth_mib ? Math.round(draft.bandwidth_mib * MIB) : 0
  if (rate !== base.max_total_bytes_per_second) patch.max_total_bytes_per_second = rate
  if (draft.concurrent_copy_enabled !== base.concurrent_copy_enabled) {
    patch.concurrent_copy_enabled = draft.concurrent_copy_enabled
  }
  const target = draft.share_target_path.trim()
  if (target !== base.share_target_path) patch.share_target_path = target
  const output = draft.share_output_root.trim() || null
  if (output !== (base.share_output_root ?? null)) patch.share_output_root = output
  if (draft.cleanup_enabled !== base.cleanup_enabled) patch.cleanup_enabled = draft.cleanup_enabled
  if (draft.cleanup_cron !== base.cleanup_cron) patch.cleanup_cron = draft.cleanup_cron
  if (
    draft.copy_retention_days !== base.copy_retention_days &&
    draft.copy_retention_days !== null
  ) {
    patch.copy_retention_days = draft.copy_retention_days
  }
  return patch
}

const utf8Bytes = (text: string) => new TextEncoder().encode(text).length

/** config.py 的 valid_share_path：空着用默认；按 / 分段，不超过 32 层，每层不空、不是 . 或 ..、不超过 255 字节 */
function sharePathProblem(raw: string): string | null {
  const value = raw.trim()
  if (!value) return null
  if (value.length > 1024) return '路径太长了'
  const inner = value.replace(/^\/+|\/+$/g, '')
  const parts = inner ? inner.split('/') : []
  if (parts.length > 32) return '最多 32 层目录'
  for (const part of parts) {
    if (!part || part === '.' || part === '..') return '不能有空的层、. 或 ..'
    if (part.includes('\\') || /[\u0000-\u001f\u007f]/.test(part)) return '不能有 \\ 和控制字符'
    if (utf8Bytes(part) > 255) return '每一层的名字太长了'
  }
  return null
}

function outputRootProblem(raw: string): string | null {
  const value = raw.trim()
  if (!value) return null
  if (!value.startsWith('/')) return '要写服务器上的绝对路径，以 / 开头'
  if (value.split('/').includes('..')) return '不能有 .. 这样的上级目录'
  return null
}

export function validatePlayback(draft: PlaybackDraft): FormErrors {
  const errors: FormErrors = {}
  const streams = draft.max_streams
  if (streams === null || !(streams >= 1)) errors.max_streams = '至少 1 路'
  else if (!Number.isInteger(streams)) errors.max_streams = '要填整数'
  const rate = draft.bandwidth_mib
  if (rate !== null && Number.isNaN(rate)) errors.bandwidth = '要填数字'
  else if (rate !== null && rate < 0) errors.bandwidth = '不能是负数'
  const days = draft.copy_retention_days
  if (days === null || Number.isNaN(days) || days < 1 || days > 365) {
    errors.retention = '要在 1 到 365 天之间'
  } else if (!Number.isInteger(days)) errors.retention = '要填整数'
  const target = sharePathProblem(draft.share_target_path)
  if (target) errors.share_target_path = target
  const output = outputRootProblem(draft.share_output_root)
  if (output) errors.share_output_root = output
  return errors
}

// ---- STRM 链接里的参数名 ----
export type UrlParamKey =
  | 'file_id'
  | 'account'
  | 'share_code'
  | 'password'
  | 'file_name'
  | 'share_id'
  | 'target_folder'
export type ParamsDraft = Record<UrlParamKey, string>

/** 顺序照 url_parameters.py 的 DEFAULT_PARAMETERS */
export const URL_PARAMS: ReadonlyArray<{ key: UrlParamKey; label: string }> = [
  { key: 'file_id', label: '文件 ID' },
  { key: 'account', label: '账号' },
  { key: 'share_code', label: '分享码' },
  { key: 'password', label: '访问码' },
  { key: 'file_name', label: '文件名' },
  { key: 'share_id', label: '分享 ID' },
  { key: 'target_folder', label: '目标目录' },
]
const RESERVED = new Set(['grant', 'token', 'user_id', 'device_id'])
const NAME = /^[A-Za-z][A-Za-z0-9_]*$/

export function paramsDraftOf(view: StrmUrlParameterView): ParamsDraft {
  const draft = {} as ParamsDraft
  for (const { key } of URL_PARAMS) draft[key] = view.parameters?.[key] ?? ''
  return draft
}

/** 交给后端的：只有和默认不一样的（空着、填成默认名的都不交） */
export function paramsBody(
  draft: ParamsDraft,
  defaults: Record<string, string>,
): Record<string, string> {
  const body: Record<string, string> = {}
  for (const { key } of URL_PARAMS) {
    const value = draft[key].trim()
    if (value && value !== defaults[key]) body[key] = value
  }
  return body
}

export function paramsChanged(view: StrmUrlParameterView, draft: ParamsDraft): boolean {
  return (
    JSON.stringify(paramsBody(draft, view.defaults)) !==
    JSON.stringify(paramsBody(paramsDraftOf(view), view.defaults))
  )
}

export function validateParams(draft: ParamsDraft, defaults: Record<string, string>): FormErrors {
  const errors: FormErrors = {}
  const byName = new Map<string, UrlParamKey[]>()
  for (const { key } of URL_PARAMS) {
    const typed = draft[key].trim()
    if (typed.length > 64) errors[key] = '最多 64 个字'
    else if (typed && !NAME.test(typed)) errors[key] = '字母开头，只能有字母、数字和下划线'
    else if (RESERVED.has(typed)) errors[key] = `不能用 ${typed}，它是授权字段`
    const name = typed || defaults[key]
    byName.set(name, [...(byName.get(name) ?? []), key])
  }
  // 重名：错写在自己填的那一格上；没人用默认名时留第一格
  for (const keys of byName.values()) {
    if (keys.length < 2) continue
    const owner = keys.find((k) => !draft[k].trim()) ?? keys[0]
    const label = URL_PARAMS.find((p) => p.key === owner)?.label
    for (const key of keys) if (key !== owner && !errors[key]) errors[key] = `和「${label}」重名了`
  }
  return errors
}

// ---- 别处改过以后 ----
/**
 * 三方合并：自己没改的字段（草稿等于原来的）换成新的；自己改了的留着；
 * 两边都改了、改得不一样的列在 clashes（再保存会盖掉别处的）。
 */
export function rebase<T extends object>(
  before: T,
  after: T,
  draft: T,
): { draft: T; clashes: Array<keyof T> } {
  const next = { ...draft }
  const clashes: Array<keyof T> = []
  for (const key of Object.keys(after) as Array<keyof T>) {
    const mine = JSON.stringify(draft[key]) !== JSON.stringify(before[key])
    const theirs = JSON.stringify(after[key]) !== JSON.stringify(before[key])
    if (!mine) next[key] = after[key]
    else if (theirs && JSON.stringify(after[key]) !== JSON.stringify(draft[key])) clashes.push(key)
  }
  return { draft: next, clashes }
}

const FIELD_OF: Record<string, string> = {
  'strm.base_url': 'base_url',
  'strm.play_mode': 'play_mode',
  'strm.min_file_size_bytes': 'min_file_size_bytes',
  'playback.max_streams': 'max_streams',
  'playback.max_total_bytes_per_second': 'bandwidth',
  'playback.share_target_path': 'share_target_path',
  'playback.share_output_root': 'share_output_root',
  'playback.cleanup_cron': 'cleanup_cron',
  'playback.copy_retention_days': 'retention',
}

/** 后端 422 的配置路径（strm.base_url 这样）对到表单格子；对不上是 null */
export function settingsField(path: string): string | null {
  return FIELD_OF[path] ?? null
}
