// features/tasks/taskSettings.ts —— 任务中心·设置：草稿、只提交改过的字段、冲突判断、校验
// PATCH /config 是深合并（services/media_workflows/stores/config.py 的 _merge）：
// 字典（timeout_seconds_by_kind）只提交改过的键，键删不掉；列表（retry_delays_seconds）整个替换。
// 校验范围照抄后端 MediaConfig / JobsConfig / Pan115Config，最终以服务端为准。
import { kindLabel } from '@/features/media/jobPresentation'
import type { MediaConfig } from '@/types/media'

export const PAN115_FIELDS = [
  'delay_multiplier',
  'path_lookup_seconds',
  'rename_seconds',
  'delete_seconds',
  'file_operation_seconds',
  'share_save_seconds',
  'folder_create_seconds',
  'task_status_check_seconds',
  'transfer_wait_multiplier',
  'transfer_wait_max',
] as const
export type Pan115Field = (typeof PAN115_FIELDS)[number]

const PAN115_DEFAULTS: Record<Pan115Field, number> = {
  delay_multiplier: 1,
  path_lookup_seconds: 0,
  rename_seconds: 0,
  delete_seconds: 0,
  file_operation_seconds: 0,
  share_save_seconds: 0,
  folder_create_seconds: 0,
  task_status_check_seconds: 0,
  transfer_wait_multiplier: 1,
  transfer_wait_max: 120,
}

/** 后端 JobsConfig 自带的按类型超时；「恢复默认」写回这些值（键删不掉） */
export const KIND_TIMEOUT_DEFAULTS: Readonly<Record<string, number>> = {
  'subscription.run': 3600,
  'strm.generate': 10800,
  'plan.execute.organize': 7200,
  'maintenance.run.library_poster_refresh': 3600,
  'maintenance.run.cloud_recycle_bin_clear': 1800,
}

export interface SettingsDraft {
  worker_concurrency: number
  retry_max_attempts: number
  retry_delays_seconds: number[]
  default_timeout_seconds: number
  timeout_seconds_by_kind: Record<string, number>
  pan115: Record<Pan115Field, number>
}

export type FieldPath = readonly string[]

export function draftFrom(config: MediaConfig): SettingsDraft {
  const pan115 = (config.pan115 ?? {}) as Partial<Record<Pan115Field, number>>
  return {
    worker_concurrency: config.worker_concurrency,
    retry_max_attempts: config.retry_max_attempts,
    retry_delays_seconds: [...(config.retry_delays_seconds ?? [])],
    default_timeout_seconds: config.jobs?.default_timeout_seconds ?? 3600,
    timeout_seconds_by_kind: { ...(config.jobs?.timeout_seconds_by_kind ?? {}) },
    pan115: Object.fromEntries(
      PAN115_FIELDS.map((f) => [f, pan115[f] ?? PAN115_DEFAULTS[f]]),
    ) as Record<Pan115Field, number>,
  }
}

/** 草稿里每个可编辑字段和它在 MediaConfig 里的路径 */
function entries(d: SettingsDraft): Array<[FieldPath, unknown]> {
  return [
    [['worker_concurrency'], d.worker_concurrency],
    [['retry_max_attempts'], d.retry_max_attempts],
    [['retry_delays_seconds'], d.retry_delays_seconds],
    [['jobs', 'default_timeout_seconds'], d.default_timeout_seconds],
    ...Object.entries(d.timeout_seconds_by_kind).map(([kind, seconds]): [FieldPath, unknown] => [
      ['jobs', 'timeout_seconds_by_kind', kind],
      seconds,
    ]),
    ...PAN115_FIELDS.map((f): [FieldPath, unknown] => [['pan115', f], d.pan115[f]]),
  ]
}

const keyOf = (path: FieldPath) => JSON.stringify(path)

function valueMap(d: SettingsDraft): Map<string, unknown> {
  return new Map(entries(d).map(([path, value]) => [keyOf(path), value]))
}

/** 草稿和底稿不同的字段（底稿里没有的按类型超时也算） */
export function changedPaths(base: SettingsDraft, draft: SettingsDraft): FieldPath[] {
  const before = valueMap(base)
  return entries(draft)
    .filter(([path, value]) => JSON.stringify(before.get(keyOf(path))) !== JSON.stringify(value))
    .map(([path]) => path)
}

/** 只含改过字段的嵌套补丁，直接作为 PATCH /config 的 patch */
export function buildPatch(base: SettingsDraft, draft: SettingsDraft): Record<string, unknown> {
  const values = valueMap(draft)
  const patch: Record<string, unknown> = {}
  for (const path of changedPaths(base, draft)) {
    let node = patch
    for (const part of path.slice(0, -1)) {
      node[part] ??= {}
      node = node[part] as Record<string, unknown>
    }
    node[path[path.length - 1]] = values.get(keyOf(path))
  }
  return patch
}

/** 409 以后：自己改过、服务端也改了（和底稿不同）的字段才算冲突 */
export function conflictingPaths(
  base: SettingsDraft,
  latest: SettingsDraft,
  dirty: readonly FieldPath[],
): FieldPath[] {
  const before = valueMap(base)
  const now = valueMap(latest)
  return dirty.filter(
    (path) => JSON.stringify(before.get(keyOf(path))) !== JSON.stringify(now.get(keyOf(path))),
  )
}

/** 以 target 为底稿，把 source 里 paths 这些字段的值搬过去（409 后换到服务端新版本时用） */
export function withChanges(
  target: SettingsDraft,
  source: SettingsDraft,
  paths: readonly FieldPath[],
): SettingsDraft {
  const next = structuredClone(target)
  const values = valueMap(source)
  for (const path of paths) {
    const value = structuredClone(values.get(keyOf(path)))
    const [head, second, third] = path
    if (head === 'jobs' && second === 'timeout_seconds_by_kind' && third)
      next.timeout_seconds_by_kind[third] = value as number
    else if (head === 'jobs' && second === 'default_timeout_seconds')
      next.default_timeout_seconds = value as number
    else if (head === 'pan115' && second) next.pan115[second as Pan115Field] = value as number
    else if (head === 'retry_delays_seconds') next.retry_delays_seconds = value as number[]
    else if (head === 'worker_concurrency' || head === 'retry_max_attempts')
      next[head] = value as number
  }
  return next
}

const LABELS: Record<string, string> = {
  worker_concurrency: '同时执行的任务数',
  retry_max_attempts: '最多重试次数',
  retry_delays_seconds: '重试间隔',
  'jobs.default_timeout_seconds': '默认超时',
  'pan115.delay_multiplier': '115 请求间隔倍数',
  'pan115.path_lookup_seconds': '115 查路径间隔',
  'pan115.rename_seconds': '115 改名间隔',
  'pan115.delete_seconds': '115 删除间隔',
  'pan115.file_operation_seconds': '115 文件操作间隔',
  'pan115.share_save_seconds': '115 转存间隔',
  'pan115.folder_create_seconds': '115 建目录间隔',
  'pan115.task_status_check_seconds': '115 查任务状态间隔',
  'pan115.transfer_wait_multiplier': '转存等待倍数',
  'pan115.transfer_wait_max': '转存最长等待',
}

// 按类型超时的键是任务类型，或「类型.模式」：后端 JobsConfig.timeout_for 先查 `kind.mode`，
// 模式来自任务输入的 mode（整理计划的执行方式、维护任务的定义类型），名字照后端 jobs/display.py
const TIMEOUT_MODE_LABELS: Readonly<Record<string, string>> = {
  organize: '整理',
  auto_save: '自动转存',
  library_poster_refresh: '刷新媒体库海报',
  cloud_recycle_bin_clear: '清空网盘回收站',
}

/** 按类型超时那一行的名字：认识的任务类型写中文，「类型.模式」写成「类型 · 模式」 */
export function timeoutKeyLabel(key: string): string {
  const label = kindLabel(key)
  if (label !== key) return label
  const dot = key.lastIndexOf('.')
  const kind = key.slice(0, dot)
  if (dot <= 0 || kindLabel(kind) === kind) return key
  const mode = key.slice(dot + 1)
  return `${kindLabel(kind)} · ${TIMEOUT_MODE_LABELS[mode] ?? mode}`
}

export function fieldLabel(path: FieldPath): string {
  if (path[0] === 'jobs' && path[1] === 'timeout_seconds_by_kind' && path[2])
    return `超时 · ${timeoutKeyLabel(path[2])}`
  return LABELS[path.join('.')] ?? path.join('.')
}

function checkRange(value: number, min: number, max: number, integer: boolean): boolean {
  return (
    Number.isFinite(value) && value >= min && value <= max && (!integer || Number.isInteger(value))
  )
}

/** 返回「字段路径 JSON → 错误说明」；空对象表示可以提交 */
export function validateDraft(d: SettingsDraft): Record<string, string> {
  const errors: Record<string, string> = {}
  const check = (path: FieldPath, ok: boolean, message: string) => {
    if (!ok) errors[keyOf(path)] = message
  }
  check(['worker_concurrency'], checkRange(d.worker_concurrency, 1, 8, true), '填 1～8 的整数')
  check(
    ['retry_max_attempts'],
    checkRange(d.retry_max_attempts, 1, Number.MAX_SAFE_INTEGER, true),
    '填大于 0 的整数',
  )
  check(
    ['retry_delays_seconds'],
    d.retry_delays_seconds.every((s) => checkRange(s, 0, Number.MAX_SAFE_INTEGER, true)),
    '每一项都要是不小于 0 的整数（秒）',
  )
  const positive = (s: number) => checkRange(s, 1, Number.MAX_SAFE_INTEGER, true)
  check(
    ['jobs', 'default_timeout_seconds'],
    positive(d.default_timeout_seconds),
    '填大于 0 的整数（秒）',
  )
  for (const [kind, seconds] of Object.entries(d.timeout_seconds_by_kind)) {
    check(['jobs', 'timeout_seconds_by_kind', kind], positive(seconds), '填大于 0 的整数（秒）')
  }
  for (const f of PAN115_FIELDS) {
    const [max, unit] =
      f === 'transfer_wait_max' ? [3600, '秒'] : f.endsWith('_multiplier') ? [10, '倍'] : [30, '秒']
    check(['pan115', f], checkRange(d.pan115[f], 0, max, false), `填 0～${max}（${unit}）`)
  }
  return errors
}

/** 「10, 30, 120」→ [10, 30, 120]；中英文逗号都认；有一项不是非负整数就返回 null */
export function parseDelays(text: string): number[] | null {
  const parts = text
    .split(/[,，\s]+/)
    .map((p) => p.trim())
    .filter(Boolean)
  const values = parts.map((p) => (/^\d+$/.test(p) ? Number(p) : NaN))
  return values.every((v) => Number.isInteger(v) && v >= 0) ? values : null
}
